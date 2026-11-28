import argparse
from pathlib import Path

import sys

from pipeline import analyze_pack
from flags import write_flags
from readers import read_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Read a Ridgeline weather data pack.")
    parser.add_argument("folder", type=Path, help="Extracted folder containing stations.csv")
    args = parser.parse_args()
    try:
        pack = read_pack(args.folder)
        output = Path.cwd() / "flags.csv"
        flags, review = analyze_pack(pack)
        for message in review:
            print(message, file=sys.stderr)
        write_flags(output, flags)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Could not process pack: {error}\n")
    print(f"Read {len(pack.stations)} stations. Wrote {len(flags)} flags to {output}")


if __name__ == "__main__":
    main()

