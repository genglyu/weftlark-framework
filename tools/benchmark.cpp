// Steady-clock wall times for a native offline loop. No JSON, network, or device I/O.
#include <weftlark/runtime.hpp>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <vector>

using namespace weftlark;
namespace {
constexpr Counter warmup = 10000;
constexpr Counter count = 100000;
using Clock = std::chrono::steady_clock;
using Samples = std::vector<std::int64_t>;
const Skill skill{"track", "1", "position", "target.1"};
struct Sink final : Platform {
    std::int64_t checksum{};
    bool try_write(const Write& w) noexcept override {
        checksum += w.values[w.values.size() - 1];
        return true;
    }
    void on_barrier(const Key&, Time, Phase, Cause) noexcept override { std::abort(); }
};

struct Echo final : LocalSkill {
    Skill identity() const noexcept override { return skill; }
    Choice decide(const Frame& f) noexcept override {
        if (!f.observation || !f.observation->clear) std::abort();
        return Propose{f.last_seq + 1, f.observation->sample, f.now_ns + 8, f.observation->values};
    }
};

void summarize(int axes, const char* label, Samples& times) {
    std::sort(times.begin(), times.end());
    std::printf("%d,%s,%zu,%lld,%lld,%lld,%lld,%lld\n", axes, label, times.size(),
                static_cast<long long>(times[count / 2 - 1]),
                static_cast<long long>(times[count * 95 / 100 - 1]),
                static_cast<long long>(times[count * 99 / 100 - 1]),
                static_cast<long long>(times[count * 999 / 1000 - 1]),
                static_cast<long long>(times.back()));
}

std::int64_t elapsed(Clock::time_point start, Clock::time_point end) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count();
}

void run(int axes) {
    Sink sink;
    Echo provider;
    Runtime<1> runtime;
    const Key key{"arm", "example", 1};
    Profile p{"arm", "bench", "mono", "palm", "v1", 1, 0, skill, 2, 10, {}};
    Delegate d{"bench", 1, "v1", skill, "hold", 1000000, {}, {}};
    Observe obs{{"mono", "v1", 0, 0}, 1, true, {}};
    for (int i = 0; i < axes; ++i) {
        char name[16]{};
        std::snprintf(name, sizeof name, "q%d", i);
        p.inputs.append({Id{std::string_view{name}}, "mrad"});
        p.axes.append({Id{std::string_view{name}}, "mrad", -1000, 1000, 2, 0});
        d.lower.append(-100);
        d.upper.append(100);
        obs.values.append(0);
    }
    Resource* r = runtime.bind(p, sink);
    if (!r || !r->receive({0, Role::issuer, key}, d).ok()) std::abort();
    Samples observe(count), propose(count), commit(count), full(count);
    for (Counter i = 1; i <= warmup + count; ++i) {
        const Time now = Time{i} * 5;
        obs.sample = i;
        obs.stamp.sampled_ns = now;
        obs.values[obs.values.size() - 1] = static_cast<std::int32_t>(i % 2);
        const auto t0 = Clock::now();
        auto sensed = r->receive({now, Role::observer, key}, obs);
        const auto t1 = Clock::now();
        auto planned = r->step(now, key, provider);
        const auto t2 = Clock::now();
        auto sent = r->receive({now, Role::writer, key}, Commit{i});
        const auto t3 = Clock::now();
        if (!sensed.ok() || !planned.ok() || !sent.write) std::abort();
        if (i <= warmup) continue;
        const auto j = i - warmup - 1;
        observe[j] = elapsed(t0, t1);
        propose[j] = elapsed(t1, t2);
        commit[j] = elapsed(t2, t3);
        full[j] = elapsed(t0, t3);
    }
    if (sink.checksum != (warmup + count) / 2) std::abort();
    summarize(axes, "observe", observe);
    summarize(axes, "step", propose);
    summarize(axes, "commit", commit);
    summarize(axes, "loop", full);
}
} // namespace

int main() {
    std::puts("axes,stage,n,p50_ns,p95_ns,p99_ns,p999_ns,max_ns");
    for (int axes : {1, 22, 32, 52, 257})
        run(axes);
}
