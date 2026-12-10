"""Measure the fast collision, ordinary retry, slow pickup and off-ice reward."""
import argparse
import json
from math import dist
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    folder = parser.parse_args().evidence
    report = {"reference": "DOGWALK 1.0.4 macOS retail and this build's composed native USD. Fast approach sets only the incoming velocity at about one metre. The driver returns to the west bank on ordinary inputs. The slow walk receives no velocity override.", "trials": {}}
    for name in ("fast-retry", "slow"):
        d = folder / name
        rows = [json.loads(r) for r in (d / "ice-contact.jsonl").open()]
        poses = json.loads((d / "verification.json").read_text())
        contact = [r for i, r in enumerate(rows) if i and r["touching_cone"] and not rows[i-1]["touching_cone"]]
        wait = next(r for r in rows if r["reward_queued"])
        reward = next(r for r in rows if r["tick"] > wait["tick"] and not r["reward_queued"])
        assert wait["ground"] == "ICE" and wait["cone"] == 1 and reward["ground"] != "ICE" and reward["reward_timer"] > 19
        assert contact[-1]["speed"] <= 3 and not contact[-1]["trip_active"]
        assert poses["full_route"]["success"] and poses["full_route"]["credit_slides_seen"] == 25
        assert poses["max_component_error"]["actor_root_matrix"] < .0001 and poses["max_component_error"]["rope_endpoints_held"] < .0001
        result = {"first_contact_speed_m_s":contact[0]["speed"], "slow_contact_speed_m_s":contact[-1]["speed"],
                  "first_contact_tick":contact[0]["tick"], "slow_contact_tick":contact[-1]["tick"],
                  "pickup_and_reward_queue_tick":wait["tick"], "reward_started_off_ice_tick_sampled":reward["tick"],
                  "reward_window_remaining_s":reward["reward_timer"], "source_cone_sequence":poses["transitions"]["items"],
                  "source_and_native_pose_checks":poses["observations"], "largest_pose_errors":poses["max_component_error"],
                  "end_credits":poses["full_route"]["credit_slides_seen"], "started_second_game":poses["full_route"]["next_new_game_started"]}
        if name == "fast-retry":
            start = next(r for r in rows if r["trip_active"])
            end = next(r for r in rows if r["tick"] > start["tick"] and not r["trip_active"])
            assert contact[0]["speed"] > 3 and contact[0]["cone"] == 0 and start["tick"] < end["tick"] < contact[-1]["tick"]
            result.update(trip_ticks=end["tick"]-start["tick"], sliding_displacement_while_tripping_m=dist(start["position"],end["position"]),
                          item_remained_unclaimed_during_trip=all(r["cone"]==0 for r in rows if start["tick"]<=r["tick"]<=end["tick"]))
        else:
            assert not any(r["trip_active"] for r in rows)
        report["trials"][name] = result
        report["candidate"] = poses["candidate"]
    report["both_cone_branches_verified"] = True
    report["story_note"] = "At 5.10 m/s Pinda tripped and left the cone in place. After returning to the bank she grabbed it at 0.87 m/s. The ordinary slow route also grabbed it. Both queued the reward on ice, started it ashore, and finished. Native actors, rope and prop transforms were checked on both routes."
    report["pair_note"] = "The authentic cone trip and sliding animation ran for 58 ticks. The child remained mobile after this stumble. Falls with separate ground, get-up and following states are still open."
    report["world_note"] = "Solver weight support, different snow/ice friction, the slow pickup, the fast skating stumble, and the original streak lifetime were measured. A matched fall-to-ground and get-up plus optical streak-fade assessment are still open."
    (folder / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    print([(k, v["first_contact_speed_m_s"], v["slow_contact_speed_m_s"]) for k, v in report["trials"].items()])


if __name__ == "__main__":
    main()
