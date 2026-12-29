#pragma once

#include <weftlark/types.hpp>

namespace weftlark {

// The adapter binds these values to authenticated channels before entering the resource clock.
// A separate scope is required for each experiment, reset or physical activation.
struct Origin {
    Id world, run, source;
};

class Scope {
    Id world_, run_;

    static constexpr bool world(Id id) noexcept { return id == "simulation" || id == "physical"; }
    static constexpr Id source_for(Role required) noexcept {
        switch (required) {
        case Role::observer:
            return "measurement";
        case Role::device:
            return "receipt";
        case Role::advisor:
            return "forecast";
        case Role::verifier:
            return "assessment";
        case Role::provider:
        case Role::issuer:
        case Role::writer:
        case Role::platform:
            return "local";
        default:
            return {};
        }
    }

  public:
    constexpr Scope(Id world_id, Id run) noexcept : world_(world_id), run_(run) {}
    constexpr Id world_id() const noexcept { return world_; }
    constexpr Id run() const noexcept { return run_; }
    constexpr bool valid() const noexcept { return world(world_) && run_.valid(); }

    // An empty result allows further checks of the inner event. It grants no authority.
    constexpr std::string_view validate(const Origin& from) const noexcept {
        const auto source = from.source;
        if (!valid() || !world(from.world) || !from.run.valid() ||
            !(source == "local" || source == "measurement" || source == "receipt" ||
              source == "assessment" || source == "forecast" || source == "truth" ||
              source == "replay"))
            return "invalid_scope";
        if (from.world != world_) return "wrong_world";
        if (from.run != run_) return "wrong_run";
        return {};
    }

    constexpr std::string_view check(const Origin& from, Role required) const noexcept {
        if (auto err = validate(from); !err.empty()) return err;
        if (from.source != source_for(required)) return "wrong_source";
        return {};
    }

    constexpr std::string_view check(const Origin& from, const Event& e) const noexcept {
        return std::visit([&](const auto& op) { return check(from, op.role); }, e);
    }
};
} // namespace weftlark
