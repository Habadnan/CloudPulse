"""Start the dashboard/API; run python3 -m agent.run separately for telemetry."""
import argparse
import os
from cloudpulse.status import classify  # Compatibility for existing callers/tests.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=3000)
    parser.add_argument('--db')
    args = parser.parse_args()
    if args.db:
        os.environ['CLOUDPULSE_DB'] = args.db
    import uvicorn
    uvicorn.run('backend.app:create_app', factory=True, host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
