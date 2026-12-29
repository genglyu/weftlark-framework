// For clang-repl only. JIT the same sources as the library, once per session.
#pragma once
#include "../src/runtime.cpp"
#include "../src/types.cpp"
#include <cstdio>

namespace lab {
using namespace weftlark;

struct Device final : Platform {
    unsigned writes{}, barriers{};
    bool allow{true};
    bool try_write(const Write&) noexcept override {
        if (allow) ++writes;
        return allow;
    }
    void on_barrier(const Key&, Time, Phase, Cause) noexcept override { ++barriers; }
};

struct Rig {
    Device device;
    Runtime<1> runtime;
    Skill skill{"dock", "1", "velocity", "station.1"};
    Key key{"R", "T42", 7};
    Profile profile{"R",
                    "base.1",
                    "mono",
                    "base",
                    "M12",
                    3,
                    6,
                    skill,
                    2,
                    10,
                    {{"forward", "mm_s", -100, 100, 20, 0}}, {{"speed", "mm_s"}}};
    Resource* lane = runtime.bind(profile, device);
    Delegate grant{"base.1", 3, "M12", skill, "K", 120, {-50}, {50}};

    void show(const Result& r) {
        std::printf("%s %s %s %s writes=%u barriers=%u\n", name(r.code).data(),
                    name(r.status.phase).data(), name(r.status.cause).data(),
                    name(r.status.outcome).data(), device.writes, device.barriers);
    }
    template <typename E> void send(Time now, const E& event) {
        show(lane->receive({now, E::role, key}, event));
    }
    void step(Time now, LocalSkill& local) { show(lane->step(now, key, local)); }
};
} // namespace lab
