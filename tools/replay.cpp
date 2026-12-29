// JSON Lines is an offline conformance transport. Nothing here is needed by the control loop.
#include <nlohmann/json.hpp>
#include <weftlark/runtime.hpp>
#include <weftlark/scope.hpp>

#include <charconv>
#include <iostream>
#include <limits>
#include <set>
#include <string>
#include <vector>

namespace {
using namespace weftlark;
using Json = nlohmann::json;

void require(bool condition) {
    if (!condition) throw Code::invalid_event;
}

// Detect duplicate members before DOM construction can silently keep just the last one.
Json parse(const std::string& line) {
    require(!line.starts_with("\xEF\xBB\xBF") && line.find('\0') == std::string::npos);
    std::vector<std::set<std::string>> members;
    return Json::parse(line, [&](int depth, Json::parse_event_t event, const Json& value) {
        require(depth <= 8);
        if (event == Json::parse_event_t::object_start) members.emplace_back();
        if (event == Json::parse_event_t::key)
            require(members.back().insert(value.get<std::string>()).second);
        if (event == Json::parse_event_t::object_end) members.pop_back();
        return true;
    });
}

std::int32_t signed32(const Json& value) {
    require(value.is_number_integer());
    if (value.is_number_unsigned())
        require(value.get<std::uint64_t>() <= std::numeric_limits<std::int32_t>::max());
    const auto n = value.get<std::int64_t>();
    require(n >= std::numeric_limits<std::int32_t>::min() &&
            n <= std::numeric_limits<std::int32_t>::max());
    return static_cast<std::int32_t>(n);
}

// Every field must be consumed once. Reject missing and unrecognized fields before dispatch.
struct Fields {
    const Json& obj;
    std::size_t used{};

    const Json& get(const char* key) {
        ++used;
        return obj.at(key);
    }
    void complete() const { require(used == obj.size()); }
    std::string_view text(const char* key) { return get(key).get_ref<const std::string&>(); }
    Id id(const char* key) {
        Id token{text(key)};
        require(token.valid());
        return token;
    }
    Counter number(const char* key, bool zero_ok = false) {
        const auto& value = get(key);
        require(value.is_number_unsigned() ||
                (value.is_number_integer() && value.get<std::int64_t>() == 0));
        const auto n = value.get<std::uint64_t>();
        require((n || zero_ok) && n <= std::numeric_limits<Counter>::max());
        return static_cast<Counter>(n);
    }
    Time ns(const char* key) {
        const auto s = text(key);
        require(!s.empty() && (s.size() == 1 || s.front() != '0'));
        Time value{};
        const auto end = s.data() + s.size();
        const auto result = std::from_chars(s.data(), end, value);
        require(result.ec == std::errc{} && result.ptr == end && value <= max_time);
        return value;
    }
    Values vector(const char* key, bool allow_empty = false) {
        const auto& list = get(key);
        require(list.is_array() && (allow_empty || !list.empty()));
        Values result;
        for (const auto& x : list)
            require(result.append(signed32(x)));
        return result;
    }
    Skill skill() { return {id("skill"), id("revision"), id("mode"), id("criterion")}; }
    Profile profile(Id resource) {
        Profile p{resource,
                  id("profile"),
                  id("clock"),
                  id("frame"),
                  id("context"),
                  number("epoch"),
                  number("floor", true),
                  skill(),
                  ns("tick_ns"),
                  ns("ttl_ns"),
                  {}};
        const auto& list = get("axes");
        require(list.is_array());
        for (const auto& axis : list) {
            Fields a{axis};
            require(p.axes.append({a.id("name"), a.id("unit"), signed32(a.get("min")),
                                   signed32(a.get("max")), signed32(a.get("max_step")),
                                   signed32(a.get("initial"))}));
            a.complete();
        }
        const auto& inputs = get("inputs");
        require(inputs.is_array());
        for (const auto& input : inputs) {
            Fields f{input};
            require(p.inputs.append({f.id("name"), f.id("unit")}));
            f.complete();
        }
        require(p.well_formed());
        return p;
    }
    Role role() {
        auto s = text("by");
        if (s == "issuer") return Role::issuer;
        if (s == "provider") return Role::provider;
        if (s == "observer") return Role::observer;
        if (s == "advisor") return Role::advisor;
        if (s == "writer") return Role::writer;
        if (s == "device") return Role::device;
        if (s == "verifier") return Role::verifier;
        if (s == "platform") return Role::platform;
        throw Code::invalid_event;
    }
    Finding finding(const char* key) {
        auto s = text(key);
        if (s == "pass") return Finding::pass;
        if (s == "fail") return Finding::fail;
        if (s == "unknown") return Finding::unknown;
        throw Code::invalid_event;
    }
    Measurement stamp() { return {id("clock"), id("context"), ns("sampled_ns"), ns("error_ns")}; }
    Event event(std::string_view op) {
        if (op == "tick") return Tick{};
        if (op == "veto") return Veto{get("active").get<bool>()};
        if (op == "reconnect") return Reconnect{number("epoch")};
        if (op == "context") return Context{id("context")};
        if (op == "delegate")
            return Delegate{id("profile"), number("epoch"),   id("context"),   skill(),
                            id("goal"),    ns("deadline_ns"), vector("lower"), vector("upper")};
        if (op == "observe")
            return Observe{stamp(), number("sample"), get("clear").get<bool>(), vector("values", true)};
        if (op == "ask") return Ask{number("request"), id("reason"), ns("until_ns")};
        if (op == "advise") return Advise{number("request"), id("context"), id("goal"), id("hint")};
        if (op == "resume") return Resume{number("request"), number("sample")};
        if (op == "propose")
            return Propose{number("seq"), number("sample"), ns("expires_ns"), vector("values")};
        if (op == "commit") return Commit{number("seq")};
        if (op == "ack") return Ack{number("seq", true)};
        if (op == "finish") return Finish{};
        if (op == "revoke") return Revoke{};
        if (op == "effect") return Effect{stamp(), number("proof"), get("exited").get<bool>()};
        if (op == "violation") return Violation{number("proof")};
        if (op == "verify")
            return Verify{number("proof"),   id("criterion"),        id("goal"),
                          finding("target"), finding("constraints"), finding("history")};
        if (op == "exit") return Exit{number("proof")};
        throw Code::invalid_event;
    }
};

struct Recorder final : Platform {
    std::optional<Write> sent;
    bool try_write(const Write& command) noexcept override {
        if (sent) std::terminate();
        sent = command;
        return true;
    }
    void on_barrier(const Key&, Time, Phase, Cause) noexcept override {}
};

class Adapter {
    Recorder device_;
    Runtime<1> runtime_;
    Resource* lane_{};
    std::optional<Scope> scope_;

    Result reply(Code code) const { return {code, lane_ ? lane_->status() : Status{}, {}}; }

    Result dispatch(const Json& obj, const Origin& origin) {
        Fields f{obj};
        if (f.text("v") != protocol_version) throw Code::unsupported_version;
        const auto op = f.text("op");
        const auto resource = f.id("resource");
        if (op == "configure") {
            const auto profile = f.profile(resource);
            f.complete();
            if (scope_) {
                if (auto error = scope_->check(origin, Role::issuer); !error.empty()) throw error;
            }
            if (lane_) return reply(Code::already_configured);
            lane_ = runtime_.bind(profile, device_);
            return reply(lane_ ? Code::ok : Code::invalid_profile);
        }
        Input in{f.ns("at_ns"), f.role(), {resource, {}, 0}};
        if (op != "tick" && op != "veto" && op != "reconnect" && op != "context") {
            in.key.task = f.id("task");
            in.key.generation = f.number("generation");
        }
        auto event = f.event(op);
        f.complete();
        if (scope_) {
            if (auto error = scope_->check(origin, event); !error.empty()) throw error;
        }
        if (!lane_) return reply(Code::unconfigured);
        return lane_->receive(in, event);
    }

    Json encode(const Result& result) const {
        const auto& state = result.status;
        Json response{{"ok", result.ok()},
                      {"code", name(result.code)},
                      {"generation", state.generation},
                      {"phase", name(state.phase)},
                      {"cause", name(state.cause)},
                      {"outcome", name(state.outcome)},
                      {"write", nullptr}};
        if (device_.sent.has_value() != result.write.has_value()) std::terminate();
        // Report what reached the simulated platform, including on negative tests.
        if (device_.sent) {
            const auto& cmd = *device_.sent;
            Json values = Json::array();
            for (std::size_t i = 0; i < cmd.values.size(); ++i)
                values.push_back(cmd.values[i]);
            response["write"] = {
                {"seq", cmd.seq}, {"ends_ns", std::to_string(cmd.ends_ns)}, {"values", values}};
        }
        return response;
    }

  public:
    explicit Adapter(std::optional<Scope> scope) : scope_(scope) {}

    Json process(const std::string& line) {
        device_.sent.reset();
        Json response;
        if (scope_)
            response = {{"scope", "1"},
                        {"world", scope_->world_id().view()},
                        {"run", scope_->run().view()},
                        {"error", nullptr},
                        {"result", nullptr}};
        bool envelope = scope_.has_value();
        Result result;
        try {
            const auto packet = parse(line);
            if (scope_) {
                Fields f{packet};
                const auto version = f.text("scope");
                const Origin source{f.id("world"), f.id("run"), f.id("source")};
                const auto& event = f.get("event");
                f.complete();
                require(event.is_object());
                if (version != "1") throw std::string_view{"unsupported_scope"};
                // Reject foreign traffic even if the inner header or timestamp is invalid.
                if (auto err = scope_->validate(source); !err.empty()) throw err;
                envelope = false;
                result = dispatch(event, source);
            } else {
                result = dispatch(packet, {});
            }
        } catch (std::string_view reason) {
            response["error"] = reason;
            return response;
        } catch (Code code) {
            result = reply(code);
        } catch (const Json::exception&) {
            result = reply(Code::invalid_event);
        }
        if (!scope_) return encode(result);
        if (envelope)
            response["error"] = "invalid_scope";
        else
            response["result"] = encode(result);
        return response;
    }
};
} // namespace

int main(int argc, char** argv) {
    std::optional<Scope> scope;
    if (argc == 3 && std::string_view(argv[1]) == "--scope")
        scope.emplace("simulation", Id{std::string_view(argv[2])});
    if (argc != 1 && (!scope || !scope->valid())) {
        std::cerr << "usage: weftlark-replay [--scope RUN]\n";
        return 2;
    }
    Adapter peer(scope);
    std::string line;
    while (std::getline(std::cin, line))
        std::cout << peer.process(line).dump() << std::endl;
    return std::cin.bad() || !std::cout ? 1 : 0;
}
