from __future__ import annotations

import argparse

from app.dnflib_runtime import DnfLib
from app.main_window import ImgCoordEditorApp


def main() -> int:
    parser = argparse.ArgumentParser(description="DNF IMG coordinate editor")
    parser.add_argument("--smoke-test", action="store_true", help="verify imports and dnflib loading")
    args = parser.parse_args()

    if args.smoke_test:
        lib = DnfLib()
        print(f"OK dnflib={lib.dll_path}")
        return 0

    app = ImgCoordEditorApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
