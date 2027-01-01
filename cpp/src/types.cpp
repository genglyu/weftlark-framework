#include <weftlark/types.hpp>
#include <unordered_set>

namespace weftlark {
bool Profile::well_formed() const noexcept {
    if (!resource.valid() || !profile.valid() || !clock.valid() || !frame.valid() ||
        !context.valid() || !epoch || !skill.valid() || tick_ns > max_time || ttl_ns > max_time ||
        !axes.valid())
        return false;
    for (std::size_t i = 0; i < inputs.size(); ++i)
        if (!inputs[i].name.valid() || !inputs[i].unit.valid()) return false;
    for (std::size_t i = 0; i < axes.size(); ++i) {
        const auto& a = axes[i];
        if (!a.name.valid() || !a.unit.valid() || a.max_step <= 0) return false;
    }
    return true;
}

bool Profile::valid() const noexcept {
    if (!well_formed() || tick_ns == 0 || ttl_ns <= tick_ns) return false;
    std::unordered_set<std::string_view> names;
    for (std::size_t i = 0; i < inputs.size(); ++i)
        if (!names.emplace(inputs[i].name.view()).second) return false;
    names.clear();
    for (std::size_t i = 0; i < axes.size(); ++i) {
        const auto& a = axes[i];
        if (a.min >= a.max || a.initial < a.min || a.initial > a.max) return false;
        if (!names.emplace(a.name.view()).second) return false;
    }
    return true;
}

std::string_view name(Code value) noexcept {
    switch (value) {
    case Code::ok:
        return "ok";
    case Code::invalid_event:
        return "invalid_event";
    case Code::unsupported_version:
        return "unsupported_version";
    case Code::unconfigured:
        return "unconfigured";
    case Code::already_configured:
        return "already_configured";
    case Code::invalid_profile:
        return "invalid_profile";
    case Code::wrong_resource:
        return "wrong_resource";
    case Code::clock_regression:
        return "clock_regression";
    case Code::wrong_role:
        return "wrong_role";
    case Code::busy:
        return "busy";
    case Code::vetoed:
        return "vetoed";
    case Code::wrong_epoch:
        return "wrong_epoch";
    case Code::wrong_generation:
        return "wrong_generation";
    case Code::wrong_task:
        return "wrong_task";
    case Code::unsupported:
        return "unsupported";
    case Code::wrong_context:
        return "wrong_context";
    case Code::wrong_goal:
        return "wrong_goal";
    case Code::invalid_window:
        return "invalid_window";
    case Code::input_count:
        return "input_count";
    case Code::axis_count:
        return "axis_count";
    case Code::out_of_scope:
        return "out_of_scope";
    case Code::step_limit:
        return "step_limit";
    case Code::wrong_phase:
        return "wrong_phase";
    case Code::wrong_request:
        return "wrong_request";
    case Code::request_order:
        return "request_order";
    case Code::untrusted_time:
        return "untrusted_time";
    case Code::unavailable_sample:
        return "unavailable_sample";
    case Code::sample_order:
        return "sample_order";
    case Code::missing_sample:
        return "missing_sample";
    case Code::stale_sample:
        return "stale_sample";
    case Code::blocked:
        return "blocked";
    case Code::reobserve:
        return "reobserve";
    case Code::sequence_order:
        return "sequence_order";
    case Code::no_candidate:
        return "no_candidate";
    case Code::overlap:
        return "overlap";
    case Code::write_failed:
        return "write_failed";
    case Code::no_dispatch:
        return "no_dispatch";
    case Code::proof_order:
        return "proof_order";
    case Code::missing_proof:
        return "missing_proof";
    case Code::stale_proof:
        return "stale_proof";
    case Code::early_proof:
        return "early_proof";
    case Code::not_exited:
        return "not_exited";
    case Code::already_verified:
        return "already_verified";
    }
    return "invalid";
}

std::string_view name(Phase value) noexcept {
    switch (value) {
    case Phase::idle:
        return "idle";
    case Phase::running:
        return "running";
    case Phase::waiting:
        return "waiting";
    case Phase::review:
        return "review";
    case Phase::retiring:
        return "retiring";
    case Phase::closed:
        return "closed";
    }
    return "invalid";
}

std::string_view name(Cause value) noexcept {
    switch (value) {
    case Cause::none:
        return "none";
    case Cause::finished:
        return "finished";
    case Cause::revoked:
        return "revoked";
    case Cause::vetoed:
        return "vetoed";
    case Cause::reconnected:
        return "reconnected";
    case Cause::context_changed:
        return "context_changed";
    case Cause::expired:
        return "expired";
    case Cause::help_expired:
        return "help_expired";
    case Cause::write_failed:
        return "write_failed";
    }
    return "invalid";
}

std::string_view name(Outcome value) noexcept {
    switch (value) {
    case Outcome::unknown:
        return "unknown";
    case Outcome::success:
        return "success";
    case Outcome::failure:
        return "failure";
    }
    return "invalid";
}
} // namespace weftlark
