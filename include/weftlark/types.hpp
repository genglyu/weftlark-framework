#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <initializer_list>
#include <optional>
#include <string_view>
#include <string>
#include <vector>
#include <variant>

namespace weftlark {
inline constexpr std::string_view protocol_version = "0.2";
using Time = std::uint64_t;
using Counter = std::uint32_t;
// One spare bit lets the entire tick and uncertainty interval be checked without wraparound.
inline constexpr Time max_time = (Time{1} << 63) - 1;

// Invalid input stays invalid. Neither identifiers nor axis vectors are truncated to fit.
class Id {
    std::string data_;

  public:
    constexpr Id() = default;
    constexpr Id(std::string_view text) {
        for (const auto c : text) {
            if (!(('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z') || ('0' <= c && c <= '9') ||
                  c == '-' || c == '_' || c == '.'))
                return;
        }
        data_ = text;
    }
    template <std::size_t N>
    constexpr Id(const char (&literal)[N])
        : Id(std::string_view(literal, literal[N - 1] == '\0' ? N - 1 : N)) {}
    constexpr bool valid() const noexcept { return !data_.empty(); }
    constexpr std::string_view view() const noexcept { return data_; }
    constexpr bool operator==(const Id&) const noexcept = default;
};

// The C++ peer keeps a short inline prefix, with no wire limit on the tail.
template <typename T> class Axes {
    std::array<T, 32> data_{};
    std::size_t used_{};
    std::vector<T> tail_;

  public:
    constexpr Axes() = default;
    constexpr Axes(std::initializer_list<T> values) {
        for (const auto& v : values)
            append(v);
    }
    constexpr bool append(const T& value) {
        if (used_ == data_.size()) tail_.push_back(value);
        else {
            data_[used_] = value;
            ++used_;
        }
        return true;
    }
    constexpr bool valid() const noexcept { return used_ != 0; }
    constexpr std::size_t size() const noexcept { return used_ + tail_.size(); }
    constexpr const T& operator[](std::size_t i) const noexcept {
        return i < used_ ? data_[i] : tail_[i - used_];
    }
    constexpr T& operator[](std::size_t i) noexcept {
        return i < used_ ? data_[i] : tail_[i - used_];
    }
    bool operator==(const Axes&) const noexcept = default;
};
using Values = Axes<std::int32_t>;

struct Signal {
    Id name, unit;
    bool operator==(const Signal&) const noexcept = default;
};

struct Axis {
    Id name, unit;
    std::int32_t min{}, max{}, max_step{}, initial{};
    bool operator==(const Axis&) const noexcept = default;
};

struct Skill {
    Id name, revision, mode, criterion;
    bool operator==(const Skill&) const noexcept = default;
    bool valid() const noexcept {
        return name.valid() && revision.valid() && mode.valid() && criterion.valid();
    }
};

struct Profile {
    Id resource, profile, clock, frame, context;
    Counter epoch{}, floor{};
    Skill skill;
    Time tick_ns{}, ttl_ns{};
    Axes<Axis> axes;
    Axes<Signal> inputs{};
    bool well_formed() const noexcept;
    bool valid() const noexcept;
};

enum class Role {
    unbound,
    issuer,
    provider,
    observer,
    advisor,
    writer,
    device,
    verifier,
    platform
};
enum class Finding { pass, fail, unknown };
enum class Phase { idle, running, waiting, review, retiring, closed };
enum class Cause {
    none,
    finished,
    revoked,
    vetoed,
    reconnected,
    context_changed,
    expired,
    help_expired,
    write_failed
};
enum class Outcome { unknown, success, failure };
enum class Code {
    ok,
    invalid_event,
    unsupported_version,
    unconfigured,
    already_configured,
    invalid_profile,
    wrong_resource,
    clock_regression,
    wrong_role,
    busy,
    vetoed,
    wrong_epoch,
    wrong_generation,
    wrong_task,
    unsupported,
    wrong_context,
    wrong_goal,
    invalid_window,
    axis_count,
    input_count,
    out_of_scope,
    step_limit,
    wrong_phase,
    wrong_request,
    request_order,
    untrusted_time,
    unavailable_sample,
    sample_order,
    missing_sample,
    stale_sample,
    blocked,
    reobserve,
    sequence_order,
    no_candidate,
    overlap,
    write_failed,
    no_dispatch,
    proof_order,
    missing_proof,
    stale_proof,
    early_proof,
    not_exited,
    already_verified
};

std::string_view name(Code) noexcept;
std::string_view name(Phase) noexcept;
std::string_view name(Cause) noexcept;
std::string_view name(Outcome) noexcept;

struct Key {
    Id resource, task;
    Counter generation{};
    bool operator==(const Key&) const noexcept = default;
};

// The trusted adapter supplies delivery time and the role bound to the input channel.
struct Input {
    Time at_ns{};
    Role by{};
    Key key;
};
struct Tick {
    static constexpr Role role = Role::platform;
};
struct Veto {
    static constexpr Role role = Role::platform;
    bool active{};
};
struct Reconnect {
    static constexpr Role role = Role::platform;
    Counter epoch{};
};
struct Context {
    static constexpr Role role = Role::platform;
    Id context;
};
struct Delegate {
    static constexpr Role role = Role::issuer;
    Id profile;
    Counter epoch{};
    Id context;
    Skill skill;
    Id goal;
    Time deadline_ns{};
    Values lower, upper;
};
struct Measurement {
    Id clock, context;
    Time sampled_ns{}, error_ns{};
    Time earliest() const noexcept { return sampled_ns - error_ns; }
};
struct Observe {
    static constexpr Role role = Role::observer;
    Measurement stamp;
    Counter sample{};
    bool clear{};
    Values values;
};
struct Ask {
    static constexpr Role role = Role::provider;
    Counter request{};
    Id reason;
    Time until_ns{};
};
struct Advise {
    static constexpr Role role = Role::advisor;
    Counter request{};
    Id context, goal, hint;
};
struct Resume {
    static constexpr Role role = Role::provider;
    Counter request{}, sample{};
};
struct Propose {
    static constexpr Role role = Role::provider;
    Counter seq{}, sample{};
    Time expires_ns{};
    Values values;
};
struct Commit {
    static constexpr Role role = Role::writer;
    Counter seq{};
};
struct Ack {
    static constexpr Role role = Role::device;
    Counter seq{};
};
struct Finish {
    static constexpr Role role = Role::provider;
};
struct Revoke {
    static constexpr Role role = Role::issuer;
};
struct Effect {
    static constexpr Role role = Role::observer;
    Measurement stamp;
    Counter proof{};
    bool exited{};
};
struct Violation {
    static constexpr Role role = Role::verifier;
    Counter proof{};
};
struct Verify {
    static constexpr Role role = Role::verifier;
    Counter proof{};
    Id criterion, goal;
    Finding target{Finding::unknown}, constraints{Finding::unknown}, history{Finding::unknown};
};
struct Exit {
    static constexpr Role role = Role::platform;
    Counter proof{};
};
using Event = std::variant<Tick, Veto, Reconnect, Context, Delegate, Observe, Ask, Advise, Resume,
                           Propose, Commit, Ack, Finish, Revoke, Effect, Violation, Verify, Exit>;

struct Status {
    Counter generation{};
    Phase phase{Phase::idle};
    Cause cause{Cause::none};
    Outcome outcome{Outcome::unknown};
};

struct Write {
    Key key;
    Counter seq{};
    Time starts_ns{}, ends_ns{};
    Values values;
};
struct Result {
    Code code{Code::ok};
    Status status;
    std::optional<Write> write;
    bool ok() const noexcept { return code == Code::ok; }
};
} // namespace weftlark
