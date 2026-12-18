"""Mint a new YOUTUBE_REFRESH_TOKEN with every scope the pipeline uses.

Run this once on your own computer (it opens a Google sign-in page in your browser):

    pip install google-auth-oauthlib
    YOUTUBE_CLIENT_ID=... YOUTUBE_CLIENT_SECRET=... python scripts/mint_youtube_refresh_token.py

Sign in with the Google account that owns the Margin of Math channel, then paste the printed
refresh token into the repo's YOUTUBE_REFRESH_TOKEN secret yourself.

Why: the current token can upload and manage playlists, but posting the pinned comment needs
youtube.force-ssl, and reading watch hours directly from YouTube needs yt-analytics.readonly.
The OAuth client must be a "Desktop app" client for this local sign-in to work.
"""

from __future__ import annotations

import os
import sys

SCOPES = [
    'https://www.googleapis.com/auth/youtube.upload',
    'https://www.googleapis.com/auth/youtube',
    'https://www.googleapis.com/auth/youtube.force-ssl',
    'https://www.googleapis.com/auth/yt-analytics.readonly',
]


def main() -> int:
    client_id = os.environ.get('YOUTUBE_CLIENT_ID', '').strip()
    client_secret = os.environ.get('YOUTUBE_CLIENT_SECRET', '').strip()
    if not (client_id and client_secret):
        print('Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET first.', file=sys.stderr)
        return 2
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_config(
        {
            'installed': {
                'client_id': client_id,
                'client_secret': client_secret,
                'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                'token_uri': 'https://oauth2.googleapis.com/token',
                'redirect_uris': ['http://localhost'],
            }
        },
        scopes=SCOPES,
    )
    creds = flow.run_local_server(port=0, access_type='offline', prompt='consent')
    if not creds.refresh_token:
        print('Google returned no refresh token; run again and approve every permission.', file=sys.stderr)
        return 1
    print('\nNew YOUTUBE_REFRESH_TOKEN (keep it private, paste it into the GitHub secret):\n')
    print(creds.refresh_token)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
