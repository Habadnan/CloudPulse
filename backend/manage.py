"""Local operator setup and enrollment-file issuance. Secrets never go to stdout."""
import argparse
import json
from pathlib import Path
import secrets
from uuid import UUID
from agent.transport import request
from cloudpulse.credentials import validate_api_url, private_destination, read_private, write_private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='command', required=True)
    init = actions.add_parser('init')
    init.add_argument('--operator-file', type=Path, required=True)
    enroll = actions.add_parser('invite')
    enroll.add_argument('--operator-file', type=Path, required=True)
    enroll.add_argument('--api-url', type=validate_api_url, default='http://127.0.0.1:3000')
    enroll.add_argument('--name', required=True)
    enroll.add_argument('--location', required=True)
    enroll.add_argument('--output', type=Path, required=True)
    revoke = actions.add_parser('revoke')
    revoke.add_argument('--operator-file', type=Path, required=True)
    revoke.add_argument('--api-url', type=validate_api_url, default='http://127.0.0.1:3000')
    revoke.add_argument('--agent-id', type=UUID, required=True)
    args = parser.parse_args()
    if args.command == 'init':
        write_private(args.operator_file, {'token': secrets.token_urlsafe(32)})
        print('Operator credential saved to the requested private file.')
    elif args.command == 'revoke':
        credential = read_private(args.operator_file)['token']
        request(args.api_url, f'/api/v1/agents/{args.agent_id}/revoke', {}, token=credential)
        print('Agent revoked. Historical data is preserved.')
    else:
        credential = read_private(args.operator_file)['token']
        with private_destination(args.output) as output:
            result = request(args.api_url, '/api/v1/enrollments',
                             {'name': args.name, 'location': args.location}, token=credential)
            json.dump(result, output)
        print('Enrollment saved to the requested private file; expires in ten minutes.')


if __name__ == '__main__':
    main()
