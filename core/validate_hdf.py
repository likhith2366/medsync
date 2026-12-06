import json, sys
from hdf import validate

if __name__ == "__main__":
    try:
        print(json.dumps(validate(sys.argv[1], json.loads(sys.argv[2]))))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
