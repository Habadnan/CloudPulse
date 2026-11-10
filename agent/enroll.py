"""Exchange a one-use enrollment file for a private agent credential file."""
import argparse
import json
from pathlib import Path
from agent.transport import request
from cloudpulse.credentials import validate_api_url, private_destination, read_private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', type=validate_api_url, default='http://127.0.0.1:3000')
    parser.add_argument('--enrollment-file', type=Path, required=True)
    parser.add_argument('--credentials', type=Path, required=True)
    args = parser.parse_args()
    invitation = read_private(args.enrollment_file)
    with private_destination(args.credentials) as output:
        result = request(args.api_url, '/api/v1/enroll', {'enrollment_token': invitation['enrollment_token']})
        json.dump({**result, 'api_url': args.api_url}, output)
    print('Agent enrolled; credentials saved to the requested private file.')


if __name__ == '__main__':
    main()
