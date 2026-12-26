// Runs the first half of Whisper (its "encoder", which listens) on the computer's graphics chip:
// Vulkan on Windows, Metal on a Mac. transcriptor/graphics.py starts it as a separate process, so a
// graphics driver that crashes can't take Transcriptor down. It reads the same model.bin that the
// ordinary engine uses, so there is no second model to download.
//
//   transcriptor-graphics --list                 one line per chip: number, kind, memory, name
//   transcriptor-graphics --run N model.bin      N = the chip's number, or "cpu" (for testing)
//
// --run answers "ready <mels> <frames out> <width>\n". Then, until its input ends, it reads a sound
// window (uint32 count, then that many float32: mels x frames) and answers the same way with the
// encoder's output (frames out x width). Problems are said on stderr, and it stops with code 1.

#include "ggml.h"
#include "ggml-alloc.h"
#include "ggml-backend.h"
#include "ggml-cpu.h"
#ifdef __APPLE__
#include "ggml-metal.h"
#include <sys/sysctl.h>
extern "C" void * MTLCreateSystemDefaultDevice(void);
#else
#include "ggml-vulkan.h"
#endif

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <exception>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#endif

namespace fs = std::filesystem;

[[noreturn]] static void fail(const std::string & why) { throw std::runtime_error(why); }

// ------------------------------------------------------------------ the chips

static ggml_backend_reg_t chips() {
#ifdef __APPLE__
    return ggml_backend_metal_reg();
#else
#ifdef _WIN32
    if (!LoadLibraryExW(L"vulkan-1.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32)) return nullptr;
#endif
    return ggml_backend_vk_reg();
#endif
}

#ifdef __APPLE__
// Every Apple Silicon Mac has one chip. Asking ggml would first prepare its whole Metal library, which
// can take 20 seconds the first time.
static int list() {
    if (!MTLCreateSystemDefaultDevice()) return 0;
    char name[128] = "Apple graphics";
    size_t size = sizeof name;
    sysctlbyname("machdep.cpu.brand_string", name, &size, nullptr, 0);
    printf("0\tgpu\t0\t%s\n", name);
    return 0;
}
#else
static int list() {
    ggml_backend_reg_t reg = chips();
    for (size_t i = 0; reg && i < ggml_backend_reg_dev_count(reg); i++) {
        ggml_backend_dev_props p;
        ggml_backend_dev_get_props(ggml_backend_reg_dev_get(reg, i), &p);
        const char * kind = p.type == GGML_BACKEND_DEVICE_TYPE_GPU  ? "gpu"
                          : p.type == GGML_BACKEND_DEVICE_TYPE_IGPU ? "igpu" : "other";
        printf("%zu\t%s\t%zu\t%s\n", i, kind, p.memory_total >> 20, p.description);
    }
    return 0;
}
#endif

// ------------------------------------------------------------------ the model file (CTranslate2's format)

enum Kind : uint8_t { F32 = 0, I8 = 1, I16 = 2, I32 = 3, F16 = 4, BF16 = 5 };

struct Variable {
    std::vector<uint32_t> shape;
    uint8_t kind = 0;
    std::vector<char> data;
    size_t count() const { size_t n = 1; for (auto d : shape) n *= d; return n; }
};

class Model {
public:
    explicit Model(const fs::path & path) : in(path, std::ios::binary) {
        if (!in) fail("can't open the model");
        const uint32_t version = number<uint32_t>();
        const std::string spec = text();
        if (version != 6 || spec != "WhisperSpec") fail("not a Whisper model this program knows");
        number<uint32_t>();                                             // the spec's revision
        const uint32_t total = number<uint32_t>();
        for (uint32_t i = 0; i < total; i++) {
            const std::string name = text();
            Variable v;
            v.shape.resize(number<uint8_t>());
            for (auto & d : v.shape) d = number<uint32_t>();
            v.kind = number<uint8_t>();
            const uint32_t bytes = number<uint32_t>();
            if (name.rfind("encoder/", 0) == 0) {
                v.data.resize(bytes);
                in.read(v.data.data(), bytes);
                vars[name.substr(8)] = std::move(v);
            } else {
                in.seekg(bytes, std::ios::cur);
            }
            if (!in) fail("the model is incomplete");
        }
    }

    bool has(const std::string & name) const { return vars.count(name) > 0; }

    const Variable & at(const std::string & name) const {
        const auto found = vars.find(name);
        if (found == vars.end()) fail("the model has no " + name);
        return found->second;
    }

    // The named numbers as float32, whatever they are stored as.
    std::vector<float> floats(const std::string & name) const {
        const Variable & v = at(name);
        const size_t n = v.count();
        static const size_t width[] = {4, 1, 2, 4, 2, 2};
        if (v.kind > BF16 || v.data.size() != n * width[v.kind]) fail("can't read " + name);
        std::vector<float> out(n);
        if (v.kind == F32) {
            memcpy(out.data(), v.data.data(), n * 4);
        } else if (v.kind == F16) {
            ggml_fp16_to_fp32_row(reinterpret_cast<const ggml_fp16_t *>(v.data.data()), out.data(), (int64_t) n);
        } else if (v.kind == BF16) {
            ggml_bf16_to_fp32_row(reinterpret_cast<const ggml_bf16_t *>(v.data.data()), out.data(), (int64_t) n);
        } else if (v.kind == I8) {                                      // each row has its own scale
            const std::vector<float> scale = floats(name + "_scale");
            if (scale.empty() || n % scale.size()) fail("can't read " + name);
            const size_t row = n / scale.size();
            for (size_t i = 0; i < n; i++) out[i] = float((signed char) v.data[i]) / scale[i / row];
        } else {
            fail("can't read " + name);
        }
        return out;
    }

private:
    std::ifstream in;
    std::map<std::string, Variable> vars;

    template <typename T> T number() {
        T value{};
        in.read(reinterpret_cast<char *>(&value), sizeof value);
        if (!in) fail("the model is incomplete");
        return value;
    }
    std::string text() {                                                // a length, then the text and a 0
        std::string s(number<uint16_t>(), '\0');
        in.read(s.data(), (std::streamsize) s.size());
        if (!in) fail("the model is incomplete");
        while (!s.empty() && s.back() == '\0') s.pop_back();
        return s;
    }
};

// ------------------------------------------------------------------ Whisper's encoder

class Encoder {
public:
    int mels = 0, frames = 0, width = 0;                                // frames: of the output (1500)

    Encoder(ggml_backend_t backend, const Model & model) : backend(backend) {
        const auto & conv = model.at("conv1/weight").shape;
        const auto & places = model.at("position_encodings/encodings").shape;
        if (conv.size() != 3 || places.size() != 2) fail("an unknown kind of Whisper model");
        mels = (int) conv[1]; frames = (int) places[0]; width = (int) places[1];
        while (model.has(layer(layers) + "ffn/linear_0/weight")) layers++;
        const std::vector<char> & h = model.at("num_heads").data;
        heads = h.size() >= 2 ? (uint8_t) h[0] | (uint8_t) h[1] << 8 : h.size() == 1 ? (uint8_t) h[0] : 0;
        if (!layers || heads <= 0 || width % heads) fail("an unknown kind of Whisper model");

        weights.reset(ggml_init({ggml_tensor_overhead() * (16 * (size_t) layers + 16), nullptr, true}));
        graph_ctx.reset(ggml_init({ggml_tensor_overhead() * GRAPH + ggml_graph_overhead_custom(GRAPH, false), nullptr, true}));
        build(model);

        buffer.reset(ggml_backend_alloc_ctx_tensors(weights.get(), backend));
        if (!buffer) fail("not enough graphics memory for this model");
        for (ggml_tensor * t = ggml_get_first_tensor(weights.get()); t; t = ggml_get_next_tensor(weights.get(), t)) {
            std::vector<float> values = model.floats(ggml_get_name(t));
            if ((int64_t) values.size() != ggml_nelements(t)) fail("an unknown kind of Whisper model");
            if (t->type == GGML_TYPE_F16) {
                std::vector<ggml_fp16_t> half(values.size());
                ggml_fp32_to_fp16_row(values.data(), half.data(), (int64_t) values.size());
                ggml_backend_tensor_set(t, half.data(), 0, ggml_nbytes(t));
            } else {
                ggml_backend_tensor_set(t, values.data(), 0, ggml_nbytes(t));
            }
        }
        for (int i = 0; i < ggml_graph_n_nodes(graph); i++) {
            if (!ggml_backend_supports_op(backend, ggml_graph_node(graph, i))) {
                fail(std::string("this graphics chip can't do ") + ggml_op_name(ggml_graph_node(graph, i)->op));
            }
        }
        allocr.reset(ggml_gallocr_new(ggml_backend_get_default_buffer_type(backend)));
        if (!ggml_gallocr_alloc_graph(allocr.get(), graph)) fail("not enough graphics memory for this model");
    }

    std::vector<float> run(const std::vector<float> & sound) {
        // The graph's memory is shared between steps, so its input is written again every time.
        ggml_backend_tensor_set(input, sound.data(), 0, ggml_nbytes(input));
        if (ggml_backend_graph_compute(backend, graph) != GGML_STATUS_SUCCESS) fail("the graphics chip gave up");
        std::vector<float> out((size_t) ggml_nelements(output));
        ggml_backend_tensor_get(output, out.data(), 0, ggml_nbytes(output));
        return out;
    }

private:
    static constexpr size_t GRAPH = 4096;
    struct Free {
        void operator()(ggml_context * p) const { ggml_free(p); }
        void operator()(ggml_backend_buffer * p) const { ggml_backend_buffer_free(p); }
        void operator()(ggml_gallocr * p) const { ggml_gallocr_free(p); }
    };
    ggml_backend_t backend;
    int layers = 0, heads = 0;
    std::unique_ptr<ggml_context, Free> weights, graph_ctx;
    std::unique_ptr<ggml_backend_buffer, Free> buffer;
    std::unique_ptr<ggml_gallocr, Free> allocr;
    ggml_cgraph * graph = nullptr;
    ggml_tensor * input = nullptr, * output = nullptr;

    static std::string layer(int i) { return "layer_" + std::to_string(i) + "/"; }

    ggml_tensor * weight(const Model & model, const std::string & name, bool half) {
        const auto & s = model.at(name).shape;                          // ours are in the opposite order
        int64_t ne[3] = {1, 1, 1};
        if (s.empty() || s.size() > 3) fail("an unknown kind of Whisper model");
        for (size_t i = 0; i < s.size(); i++) ne[i] = s[s.size() - 1 - i];
        ggml_tensor * t = ggml_new_tensor(weights.get(), half ? GGML_TYPE_F16 : GGML_TYPE_F32, (int) s.size(), ne);
        ggml_set_name(t, name.c_str());
        return t;
    }

    void build(const Model & model) {
        ggml_context * c = graph_ctx.get();
        const auto linear = [&](const std::string & name, ggml_tensor * x) {
            x = ggml_mul_mat(c, weight(model, name + "/weight", true), x);
            return ggml_add(c, x, weight(model, name + "/bias", false));
        };
        const auto norm = [&](const std::string & name, ggml_tensor * x) {
            x = ggml_mul(c, ggml_norm(c, x, 1e-5f), weight(model, name + "/gamma", false));
            return ggml_add(c, x, weight(model, name + "/beta", false));
        };
        const auto conv = [&](const std::string & name, ggml_tensor * x, int stride) {
            x = ggml_conv_1d_ph(c, weight(model, name + "/weight", true), x, stride, 1);
            ggml_tensor * bias = weight(model, name + "/bias", false);
            return ggml_gelu_erf(c, ggml_add(c, x, ggml_reshape_2d(c, bias, 1, width)));
        };

        input = ggml_new_tensor_2d(c, GGML_TYPE_F32, 2 * frames, mels);
        ggml_set_input(input);
        ggml_tensor * x = conv("conv2", conv("conv1", input, 1), 2);
        x = ggml_cont(c, ggml_transpose(c, x));
        x = ggml_add(c, x, weight(model, "position_encodings/encodings", false));

        const int head = width / heads;
        for (int i = 0; i < layers; i++) {
            const std::string at = layer(i);
            ggml_tensor * n = norm(at + "self_attention/layer_norm", x);
            ggml_tensor * qkv = linear(at + "self_attention/linear_0", n);   // the three side by side
            const auto part = [&](int k) {
                ggml_tensor * t = ggml_view_3d(c, qkv, head, heads, frames, head * qkv->nb[0], qkv->nb[1],
                                               (size_t) k * width * qkv->nb[0]);
                return ggml_permute(c, t, 0, 2, 1, 3);
            };
            ggml_tensor * q = ggml_cont(c, part(0));
            ggml_tensor * k = ggml_cast(c, part(1), GGML_TYPE_F16);
            ggml_tensor * v = ggml_cast(c, part(2), GGML_TYPE_F16);
            ggml_tensor * a = ggml_flash_attn_ext(c, q, k, v, nullptr, 1.0f / std::sqrt((float) head), 0.0f, 0.0f);
            a = ggml_reshape_2d(c, a, width, frames);
            x = ggml_add(c, x, linear(at + "self_attention/linear_1", a));
            n = norm(at + "ffn/layer_norm", x);
            n = ggml_gelu_erf(c, linear(at + "ffn/linear_0", n));
            x = ggml_add(c, x, linear(at + "ffn/linear_1", n));
        }
        output = norm("layer_norm", x);
        ggml_set_output(output);
        graph = ggml_new_graph_custom(c, GRAPH, false);
        ggml_build_forward_expand(graph, output);
    }
};

// ------------------------------------------------------------------ talking to Transcriptor

static bool take(void * to, size_t bytes) { return fread(to, 1, bytes, stdin) == bytes; }

static int run(const fs::path & chip, const fs::path & file) {
    ggml_backend_t backend = nullptr;
    if (chip == "cpu") {
        backend = ggml_backend_cpu_init();
        if (backend) ggml_backend_cpu_set_n_threads(backend, std::max(1, (int) std::thread::hardware_concurrency() / 2));
    } else {
        ggml_backend_reg_t reg = chips();
        const size_t number = std::stoul(chip.string());
        if (!reg || number >= ggml_backend_reg_dev_count(reg)) fail("the graphics chip isn't there any more");
        backend = ggml_backend_dev_init(ggml_backend_reg_dev_get(reg, number), nullptr);
    }
    if (!backend) fail("can't start the graphics chip");
    std::unique_ptr<Encoder> encoder;
    {
        const Model model(file);
        encoder = std::make_unique<Encoder>(backend, model);
    }
    printf("ready %d %d %d\n", encoder->mels, encoder->frames, encoder->width);
    fflush(stdout);

    std::vector<float> sound((size_t) encoder->mels * 2 * encoder->frames);
    uint32_t count = 0;
    while (take(&count, sizeof count)) {
        if (count != sound.size()) fail("a sound window of the wrong size");
        if (!take(sound.data(), sound.size() * sizeof(float))) break;
        const std::vector<float> out = encoder->run(sound);
        count = (uint32_t) out.size();
        if (fwrite(&count, sizeof count, 1, stdout) != 1 || fwrite(out.data(), sizeof(float), out.size(), stdout) != out.size()) break;
        fflush(stdout);
    }
    encoder.reset();
    ggml_backend_free(backend);
    return 0;
}

static int start(const std::vector<fs::path> & args) {
#ifdef _WIN32
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);   // no crash windows
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    ggml_log_set([](ggml_log_level level, const char * text, void *) {
        if (level == GGML_LOG_LEVEL_ERROR) fputs(text, stderr);
    }, nullptr);
    int code = 2;
    try {
        if (args.size() == 1 && args[0] == "--list") code = list();
        else if (args.size() == 3 && args[0] == "--run") code = run(args[1], args[2]);
        else fputs("usage: transcriptor-graphics --list | --run <chip> <model.bin>\n", stderr);
    } catch (const std::exception & e) {
        fprintf(stderr, "%s\n", e.what());
        code = 1;
    }
    fflush(stdout);
    fflush(stderr);
    std::_Exit(code);                                                   // graphics drivers may crash while closing
}

#ifdef _WIN32
int wmain(int argc, wchar_t ** argv) {
#else
int main(int argc, char ** argv) {
#endif
    return start({argv + 1, argv + argc});
}
