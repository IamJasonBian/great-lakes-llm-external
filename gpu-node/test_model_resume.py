"""Run with: python3 test_model_resume.py"""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("model_resume", pathlib.Path(__file__).with_name("model-resume.py"))
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)

OBS = {"active": False, "result": "success", "boot_id": "b1", "hold": False, "marker": False, "temp": 70.0}


def step(state, **obs):
    return mr.decide(state, {**OBS, **obs})


def test_running_model_is_left_alone():
    s, start, _ = step({}, active=True)
    assert not start and s["was_active"]


def test_manual_stop_is_not_resumed():
    s, _, _ = step({}, active=True)
    s, start, msg = step(s)
    assert not start and "on purpose" in msg and not s["tripped"]
    assert not step(s)[1]


def test_crash_resumes_after_two_cool_checks():
    s, start, _ = step({"was_active": True, "boot_id": "b1"}, result="exit-code")
    assert not start and s["tripped"]
    s, start, msg = step(s, result="exit-code")
    assert start and "starting" in msg and not s["tripped"]


def test_reboot_while_running_resumes_only_when_cool():
    s, start, msg = step({"was_active": True, "boot_id": "old"}, temp=88.0)
    assert not start and "waiting to cool" in msg and s["tripped"]
    s, start, _ = step(s, temp=74.0)
    assert not start
    s, start, _ = step(s, temp=84.0)   # warmed up again: the count starts over
    assert not start and s["cool_checks"] == 0
    s, start, _ = step(s, temp=74.0)
    s, start, _ = step(s, temp=73.0)
    assert start


def test_reboot_while_stopped_is_not_resumed():
    assert not step({"was_active": False, "boot_id": "old"})[1]


def test_hold_file_and_dead_gpu_block_resume():
    tripped = {"tripped": True, "reason": "x", "boot_id": "b1", "cool_checks": 1}
    assert not step(tripped, hold=True)[1]
    s, start, msg = step(tripped, temp=None)
    assert not start and "not answering" in msg


def test_guard_marker_counts_as_a_trip():
    s, start, _ = step({}, marker=True)
    assert s["tripped"] and not start
    assert step(s, marker=True)[1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
