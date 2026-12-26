"""Report viewer inputs without rendering or building models."""

import argparse
import asyncio

from .discovery import discover
from .selection import select_model


def input_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("filename", help="STL, 3MF, GLB or Python model file")
    parser.add_argument("--trust-python", action="store_true",
                        help="execute trusted Python and imports with your privileges")
    parser.add_argument("--model", type=int, help="select a zero-based model index")
    parser.add_argument("--state-dir", help="private Glial state directory (requires glial-py[grip])")
    return parser


def load_input(argv, description):
    parser = input_parser(description)
    args = parser.parse_args(argv)
    try:
        doc = discover(args.filename, trust_python=args.trust_python)
        selected = asyncio.run(select_model(doc, args.model, args.state_dir))
    except (Exception, SystemExit) as exc:
        parser.error(f"{args.filename}: {type(exc).__name__}: {exc}")
    return doc, selected, args.state_dir


def main(argv=None):
    doc, selected, _ = load_input(argv, __doc__)
    print(f"{doc.kind}: {doc.path}")
    for i, model in enumerate(doc.models):
        examples = f" ({', '.join(model.examples)})" if model.examples else ""
        default = " [default]" if i == doc.default_index else ""
        active = " [selected]" if i == selected else ""
        print(f"  {i}: {model.name}{examples}{default}{active}")


if __name__ == "__main__":
    main()
