"""Container entrypoint honoring Cloud Run's injected PORT."""
import os
import uvicorn


def main():
    port = int(os.getenv('PORT', '3000'))
    if not 1 <= port <= 65535:
        raise ValueError('PORT must be between 1 and 65535')
    uvicorn.run('backend.app:create_app', factory=True, host='0.0.0.0', port=port,
                proxy_headers=False)


if __name__ == '__main__':
    main()
