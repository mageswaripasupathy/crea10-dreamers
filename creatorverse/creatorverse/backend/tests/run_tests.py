"""Run all backend tests without pytest: python3 -m backend.tests.run_tests"""
import importlib
import inspect
import sys
import traceback

MODULES = ["backend.tests.test_core", "backend.tests.test_api", "backend.tests.test_seed"]
passed = failed = 0
for name in MODULES:
    mod = importlib.import_module(name)
    for fn_name, fn in inspect.getmembers(mod, inspect.isfunction):
        if not fn_name.startswith("test_"):
            continue
        try:
            fn()
            passed += 1
            print(f"PASS {name}.{fn_name}")
        except Exception:
            failed += 1
            print(f"FAIL {name}.{fn_name}")
            traceback.print_exc()
print(f"\n{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
