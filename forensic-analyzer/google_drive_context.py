"""
Google Drive Context Manager for Forensic Analyzer

This module provides persistent context storage using Google Drive to overcome
Claude's context window limitations. It enables:
- Session persistence and recovery
- Chunked context storage with intelligent summarization
- Project state management across multiple conversations
"""

import os
import json
import hashlib
import datetime
from io import BytesIO
from typing import Optional, Dict, List, Any
import requests

# Google OAuth2 configuration
GOOGLE_OAUTH_SCOPES = [
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive.appdata'
]

GOOGLE_TOKEN_URL = 'https://oauth2.googleapis.com/token'
GOOGLE_AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
DRIVE_API_URL = 'https://www.googleapis.com/drive/v3'
DRIVE_UPLOAD_URL = 'https://www.googleapis.com/upload/drive/v3'


class GoogleDriveAuth:
    """Handles Google Drive OAuth2 authentication."""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.access_token = None
        self.refresh_token = None
        self.token_expiry = None

    def get_auth_url(self, state: str = None) -> str:
        """Generate the Google OAuth2 authorization URL."""
        params = {
            'client_id': self.client_id,
            'redirect_uri': self.redirect_uri,
            'response_type': 'code',
            'scope': ' '.join(GOOGLE_OAUTH_SCOPES),
            'access_type': 'offline',
            'prompt': 'consent'
        }
        if state:
            params['state'] = state

        query = '&'.join(f'{k}={requests.utils.quote(str(v))}' for k, v in params.items())
        return f'{GOOGLE_AUTH_URL}?{query}'

    def exchange_code(self, code: str) -> Dict:
        """Exchange authorization code for tokens."""
        response = requests.post(GOOGLE_TOKEN_URL, data={
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': self.redirect_uri
        })

        if response.status_code != 200:
            raise Exception(f'Token exchange failed: {response.text}')

        tokens = response.json()
        self.access_token = tokens.get('access_token')
        self.refresh_token = tokens.get('refresh_token')
        self.token_expiry = datetime.datetime.now() + datetime.timedelta(
            seconds=tokens.get('expires_in', 3600)
        )

        return tokens

    def refresh_access_token(self) -> str:
        """Refresh the access token using the refresh token."""
        if not self.refresh_token:
            raise Exception('No refresh token available')

        response = requests.post(GOOGLE_TOKEN_URL, data={
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'refresh_token': self.refresh_token,
            'grant_type': 'refresh_token'
        })

        if response.status_code != 200:
            raise Exception(f'Token refresh failed: {response.text}')

        tokens = response.json()
        self.access_token = tokens.get('access_token')
        self.token_expiry = datetime.datetime.now() + datetime.timedelta(
            seconds=tokens.get('expires_in', 3600)
        )

        return self.access_token

    def get_valid_token(self) -> str:
        """Get a valid access token, refreshing if necessary."""
        if not self.access_token:
            raise Exception('Not authenticated')

        if self.token_expiry and datetime.datetime.now() >= self.token_expiry:
            return self.refresh_access_token()

        return self.access_token

    def set_tokens(self, access_token: str, refresh_token: str, expires_in: int = 3600):
        """Set tokens directly (for loading from storage)."""
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_expiry = datetime.datetime.now() + datetime.timedelta(seconds=expires_in)


class GoogleDriveStorage:
    """Handles file operations on Google Drive."""

    FOLDER_NAME = 'ForensicAnalyzer_Context'

    def __init__(self, auth: GoogleDriveAuth):
        self.auth = auth
        self._folder_id = None

    def _get_headers(self) -> Dict:
        """Get authorization headers."""
        return {'Authorization': f'Bearer {self.auth.get_valid_token()}'}

    def _ensure_folder(self) -> str:
        """Ensure the context folder exists, create if not."""
        if self._folder_id:
            return self._folder_id

        # Search for existing folder
        response = requests.get(
            f'{DRIVE_API_URL}/files',
            headers=self._get_headers(),
            params={
                'q': f"name='{self.FOLDER_NAME}' and mimeType='application/vnd.google-apps.folder' and trashed=false",
                'spaces': 'drive',
                'fields': 'files(id, name)'
            }
        )

        if response.status_code == 200:
            files = response.json().get('files', [])
            if files:
                self._folder_id = files[0]['id']
                return self._folder_id

        # Create folder if not exists
        response = requests.post(
            f'{DRIVE_API_URL}/files',
            headers={**self._get_headers(), 'Content-Type': 'application/json'},
            json={
                'name': self.FOLDER_NAME,
                'mimeType': 'application/vnd.google-apps.folder'
            }
        )

        if response.status_code not in [200, 201]:
            raise Exception(f'Failed to create folder: {response.text}')

        self._folder_id = response.json()['id']
        return self._folder_id

    def save_file(self, filename: str, content: str, metadata: Dict = None) -> str:
        """Save a file to Google Drive."""
        folder_id = self._ensure_folder()

        # Check if file exists
        existing = self._find_file(filename)

        file_metadata = {
            'name': filename,
            'parents': [folder_id],
            'properties': metadata or {}
        }

        if existing:
            # Update existing file
            response = requests.patch(
                f'{DRIVE_UPLOAD_URL}/files/{existing}?uploadType=media',
                headers={**self._get_headers(), 'Content-Type': 'application/json'},
                data=content.encode('utf-8')
            )
        else:
            # Create new file
            boundary = '===boundary==='
            body = self._create_multipart_body(file_metadata, content, boundary)

            response = requests.post(
                f'{DRIVE_UPLOAD_URL}/files?uploadType=multipart',
                headers={
                    **self._get_headers(),
                    'Content-Type': f'multipart/related; boundary={boundary}'
                },
                data=body
            )

        if response.status_code not in [200, 201]:
            raise Exception(f'Failed to save file: {response.text}')

        return response.json()['id']

    def _create_multipart_body(self, metadata: Dict, content: str, boundary: str) -> bytes:
        """Create multipart body for file upload."""
        body = f'--{boundary}\r\n'
        body += 'Content-Type: application/json; charset=UTF-8\r\n\r\n'
        body += json.dumps(metadata) + '\r\n'
        body += f'--{boundary}\r\n'
        body += 'Content-Type: text/plain; charset=UTF-8\r\n\r\n'
        body += content + '\r\n'
        body += f'--{boundary}--'
        return body.encode('utf-8')

    def load_file(self, filename: str) -> Optional[str]:
        """Load a file from Google Drive."""
        file_id = self._find_file(filename)
        if not file_id:
            return None

        response = requests.get(
            f'{DRIVE_API_URL}/files/{file_id}?alt=media',
            headers=self._get_headers()
        )

        if response.status_code != 200:
            return None

        return response.text

    def _find_file(self, filename: str) -> Optional[str]:
        """Find a file by name in the context folder."""
        folder_id = self._ensure_folder()

        response = requests.get(
            f'{DRIVE_API_URL}/files',
            headers=self._get_headers(),
            params={
                'q': f"name='{filename}' and '{folder_id}' in parents and trashed=false",
                'spaces': 'drive',
                'fields': 'files(id, name)'
            }
        )

        if response.status_code == 200:
            files = response.json().get('files', [])
            if files:
                return files[0]['id']

        return None

    def list_files(self, prefix: str = None) -> List[Dict]:
        """List files in the context folder."""
        folder_id = self._ensure_folder()

        query = f"'{folder_id}' in parents and trashed=false"
        if prefix:
            query += f" and name contains '{prefix}'"

        response = requests.get(
            f'{DRIVE_API_URL}/files',
            headers=self._get_headers(),
            params={
                'q': query,
                'spaces': 'drive',
                'fields': 'files(id, name, modifiedTime, properties)',
                'orderBy': 'modifiedTime desc'
            }
        )

        if response.status_code != 200:
            return []

        return response.json().get('files', [])

    def delete_file(self, filename: str) -> bool:
        """Delete a file from Google Drive."""
        file_id = self._find_file(filename)
        if not file_id:
            return False

        response = requests.delete(
            f'{DRIVE_API_URL}/files/{file_id}',
            headers=self._get_headers()
        )

        return response.status_code == 204


class ContextChunk:
    """Represents a chunk of context with metadata."""

    def __init__(self, chunk_id: str, content: str, summary: str = None,
                 chunk_type: str = 'general', timestamp: str = None,
                 token_count: int = 0):
        self.chunk_id = chunk_id
        self.content = content
        self.summary = summary or self._generate_summary(content)
        self.chunk_type = chunk_type
        self.timestamp = timestamp or datetime.datetime.now().isoformat()
        self.token_count = token_count or self._estimate_tokens(content)

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Estimate token count (rough approximation: 1 token ~ 4 chars)."""
        return len(text) // 4

    @staticmethod
    def _generate_summary(content: str, max_length: int = 200) -> str:
        """Generate a simple summary of the content."""
        if len(content) <= max_length:
            return content

        # Find a good break point
        truncated = content[:max_length]
        last_period = truncated.rfind('.')
        if last_period > max_length // 2:
            return truncated[:last_period + 1]
        return truncated + '...'

    def to_dict(self) -> Dict:
        """Convert to dictionary for serialization."""
        return {
            'chunk_id': self.chunk_id,
            'content': self.content,
            'summary': self.summary,
            'chunk_type': self.chunk_type,
            'timestamp': self.timestamp,
            'token_count': self.token_count
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'ContextChunk':
        """Create from dictionary."""
        return cls(
            chunk_id=data['chunk_id'],
            content=data['content'],
            summary=data.get('summary'),
            chunk_type=data.get('chunk_type', 'general'),
            timestamp=data.get('timestamp'),
            token_count=data.get('token_count', 0)
        )


class ContextManager:
    """
    Manages context storage, chunking, and retrieval.

    This is the core class that solves the context window limitation by:
    1. Breaking large contexts into manageable chunks
    2. Storing chunks with summaries in Google Drive
    3. Intelligently loading relevant context based on current needs
    4. Maintaining project state across sessions
    """

    MAX_CHUNK_TOKENS = 2000  # Max tokens per chunk
    MAX_CONTEXT_TOKENS = 100000  # Claude's approximate context limit
    SUMMARY_RESERVE = 10000  # Reserve tokens for summaries when context is full

    def __init__(self, storage: GoogleDriveStorage, project_id: str = None):
        self.storage = storage
        self.project_id = project_id or self._generate_project_id()
        self.chunks: List[ContextChunk] = []
        self.project_metadata: Dict = {}
        self._load_project()

    @staticmethod
    def _generate_project_id() -> str:
        """Generate a unique project ID."""
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        random_suffix = hashlib.md5(os.urandom(8)).hexdigest()[:6]
        return f'project_{timestamp}_{random_suffix}'

    def _get_manifest_filename(self) -> str:
        """Get the manifest filename for this project."""
        return f'{self.project_id}_manifest.json'

    def _get_chunk_filename(self, chunk_id: str) -> str:
        """Get the filename for a chunk."""
        return f'{self.project_id}_chunk_{chunk_id}.json'

    def _load_project(self):
        """Load project metadata and chunk index from Drive."""
        manifest_content = self.storage.load_file(self._get_manifest_filename())
        if manifest_content:
            manifest = json.loads(manifest_content)
            self.project_metadata = manifest.get('metadata', {})
            chunk_ids = manifest.get('chunks', [])

            # Load chunk summaries (not full content to save memory)
            self.chunks = []
            for chunk_id in chunk_ids:
                chunk_content = self.storage.load_file(self._get_chunk_filename(chunk_id))
                if chunk_content:
                    chunk_data = json.loads(chunk_content)
                    self.chunks.append(ContextChunk.from_dict(chunk_data))

    def save_project(self):
        """Save project metadata and chunk index to Drive."""
        manifest = {
            'project_id': self.project_id,
            'metadata': self.project_metadata,
            'chunks': [c.chunk_id for c in self.chunks],
            'total_tokens': sum(c.token_count for c in self.chunks),
            'last_updated': datetime.datetime.now().isoformat()
        }

        self.storage.save_file(
            self._get_manifest_filename(),
            json.dumps(manifest, indent=2)
        )

    def add_context(self, content: str, context_type: str = 'general',
                    summary: str = None) -> List[str]:
        """
        Add content to the context, automatically chunking if necessary.

        Returns list of chunk IDs created.
        """
        chunks_created = []
        estimated_tokens = ContextChunk._estimate_tokens(content)

        if estimated_tokens <= self.MAX_CHUNK_TOKENS:
            # Single chunk
            chunk = self._create_chunk(content, context_type, summary)
            chunks_created.append(chunk.chunk_id)
        else:
            # Split into multiple chunks
            chunks = self._split_content(content, context_type)
            for chunk in chunks:
                chunks_created.append(chunk.chunk_id)

        self.save_project()
        return chunks_created

    def _create_chunk(self, content: str, context_type: str,
                      summary: str = None) -> ContextChunk:
        """Create and save a new chunk."""
        chunk_id = hashlib.md5(
            f'{self.project_id}_{len(self.chunks)}_{datetime.datetime.now().isoformat()}'.encode()
        ).hexdigest()[:12]

        chunk = ContextChunk(
            chunk_id=chunk_id,
            content=content,
            summary=summary,
            chunk_type=context_type
        )

        # Save chunk to Drive
        self.storage.save_file(
            self._get_chunk_filename(chunk_id),
            json.dumps(chunk.to_dict(), indent=2)
        )

        self.chunks.append(chunk)
        return chunk

    def _split_content(self, content: str, context_type: str) -> List[ContextChunk]:
        """Split large content into multiple chunks."""
        chunks = []

        # Try to split on paragraph boundaries
        paragraphs = content.split('\n\n')
        current_chunk = ''

        for para in paragraphs:
            test_chunk = current_chunk + '\n\n' + para if current_chunk else para

            if ContextChunk._estimate_tokens(test_chunk) > self.MAX_CHUNK_TOKENS:
                if current_chunk:
                    chunk = self._create_chunk(current_chunk.strip(), context_type)
                    chunks.append(chunk)
                current_chunk = para
            else:
                current_chunk = test_chunk

        # Don't forget the last chunk
        if current_chunk.strip():
            chunk = self._create_chunk(current_chunk.strip(), context_type)
            chunks.append(chunk)

        return chunks

    def get_context_for_session(self, max_tokens: int = None,
                                required_types: List[str] = None,
                                include_full_recent: int = 3) -> str:
        """
        Get optimized context for a new session.

        Args:
            max_tokens: Maximum tokens to include (defaults to MAX_CONTEXT_TOKENS)
            required_types: Types of context that must be included
            include_full_recent: Number of most recent chunks to include in full

        Returns:
            Formatted context string optimized for the token limit.
        """
        max_tokens = max_tokens or (self.MAX_CONTEXT_TOKENS - self.SUMMARY_RESERVE)

        if not self.chunks:
            return ''

        # Sort chunks by timestamp (most recent last)
        sorted_chunks = sorted(self.chunks, key=lambda c: c.timestamp)

        context_parts = []
        tokens_used = 0

        # First, include project metadata
        if self.project_metadata:
            meta_str = f"=== PROJECT STATE ===\n{json.dumps(self.project_metadata, indent=2)}\n"
            meta_tokens = ContextChunk._estimate_tokens(meta_str)
            if tokens_used + meta_tokens < max_tokens:
                context_parts.append(meta_str)
                tokens_used += meta_tokens

        # Include full content of most recent chunks
        recent_chunks = sorted_chunks[-include_full_recent:]
        older_chunks = sorted_chunks[:-include_full_recent] if len(sorted_chunks) > include_full_recent else []

        # Add summaries of older chunks
        if older_chunks:
            summary_header = "\n=== PREVIOUS CONTEXT (SUMMARIES) ===\n"
            context_parts.append(summary_header)
            tokens_used += ContextChunk._estimate_tokens(summary_header)

            for chunk in older_chunks:
                if required_types and chunk.chunk_type not in required_types:
                    continue

                summary_entry = f"\n[{chunk.chunk_type.upper()} - {chunk.timestamp}]\n{chunk.summary}\n"
                summary_tokens = ContextChunk._estimate_tokens(summary_entry)

                if tokens_used + summary_tokens < max_tokens:
                    context_parts.append(summary_entry)
                    tokens_used += summary_tokens

        # Add full content of recent chunks
        if recent_chunks:
            recent_header = "\n=== RECENT CONTEXT (FULL) ===\n"
            context_parts.append(recent_header)
            tokens_used += ContextChunk._estimate_tokens(recent_header)

            for chunk in recent_chunks:
                full_entry = f"\n[{chunk.chunk_type.upper()} - {chunk.timestamp}]\n{chunk.content}\n"
                full_tokens = ContextChunk._estimate_tokens(full_entry)

                if tokens_used + full_tokens < max_tokens:
                    context_parts.append(full_entry)
                    tokens_used += full_tokens
                else:
                    # Fall back to summary if full content is too large
                    summary_entry = f"\n[{chunk.chunk_type.upper()} - {chunk.timestamp}]\n{chunk.summary}\n"
                    context_parts.append(summary_entry)
                    tokens_used += ContextChunk._estimate_tokens(summary_entry)

        return ''.join(context_parts)

    def get_chunk_by_type(self, chunk_type: str) -> List[ContextChunk]:
        """Get all chunks of a specific type."""
        return [c for c in self.chunks if c.chunk_type == chunk_type]

    def update_metadata(self, key: str, value: Any):
        """Update project metadata."""
        self.project_metadata[key] = value
        self.save_project()

    def get_session_state(self) -> Dict:
        """Get the current session state for resuming work."""
        return {
            'project_id': self.project_id,
            'metadata': self.project_metadata,
            'chunk_count': len(self.chunks),
            'total_tokens': sum(c.token_count for c in self.chunks),
            'chunk_types': list(set(c.chunk_type for c in self.chunks)),
            'last_updated': max((c.timestamp for c in self.chunks), default=None)
        }

    @classmethod
    def list_projects(cls, storage: GoogleDriveStorage) -> List[Dict]:
        """List all available projects."""
        files = storage.list_files('project_')

        projects = []
        for f in files:
            if f['name'].endswith('_manifest.json'):
                content = storage.load_file(f['name'])
                if content:
                    manifest = json.loads(content)
                    projects.append({
                        'project_id': manifest.get('project_id'),
                        'total_tokens': manifest.get('total_tokens', 0),
                        'chunk_count': len(manifest.get('chunks', [])),
                        'last_updated': manifest.get('last_updated'),
                        'metadata': manifest.get('metadata', {})
                    })

        return sorted(projects, key=lambda p: p.get('last_updated', ''), reverse=True)


class SessionManager:
    """
    Manages session persistence and recovery.

    This allows users to:
    - Save their current session state
    - Resume sessions from any point
    - Branch sessions for different analysis paths
    """

    def __init__(self, storage: GoogleDriveStorage):
        self.storage = storage

    def save_session(self, session_id: str, session_data: Dict) -> str:
        """Save a session snapshot."""
        session_data['saved_at'] = datetime.datetime.now().isoformat()
        session_data['session_id'] = session_id

        filename = f'session_{session_id}.json'
        self.storage.save_file(filename, json.dumps(session_data, indent=2))

        return session_id

    def load_session(self, session_id: str) -> Optional[Dict]:
        """Load a session by ID."""
        filename = f'session_{session_id}.json'
        content = self.storage.load_file(filename)

        if content:
            return json.loads(content)
        return None

    def list_sessions(self) -> List[Dict]:
        """List all saved sessions."""
        files = self.storage.list_files('session_')

        sessions = []
        for f in files:
            if f['name'].startswith('session_') and f['name'].endswith('.json'):
                content = self.storage.load_file(f['name'])
                if content:
                    session = json.loads(content)
                    sessions.append({
                        'session_id': session.get('session_id'),
                        'saved_at': session.get('saved_at'),
                        'project_id': session.get('project_id'),
                        'description': session.get('description', 'No description')
                    })

        return sorted(sessions, key=lambda s: s.get('saved_at', ''), reverse=True)

    def create_branch(self, from_session_id: str, new_session_id: str,
                      branch_description: str) -> Optional[str]:
        """Create a new session branch from an existing session."""
        original = self.load_session(from_session_id)
        if not original:
            return None

        branched = original.copy()
        branched['session_id'] = new_session_id
        branched['branched_from'] = from_session_id
        branched['branch_description'] = branch_description
        branched['saved_at'] = datetime.datetime.now().isoformat()

        self.save_session(new_session_id, branched)
        return new_session_id


# Utility functions for easy integration

def create_context_system(client_id: str, client_secret: str,
                          redirect_uri: str) -> tuple:
    """
    Create a complete context management system.

    Returns (auth, storage, context_manager, session_manager) tuple.
    """
    auth = GoogleDriveAuth(client_id, client_secret, redirect_uri)
    storage = GoogleDriveStorage(auth)
    context_manager = ContextManager(storage)
    session_manager = SessionManager(storage)

    return auth, storage, context_manager, session_manager


def generate_context_prompt(context_manager: ContextManager,
                            user_request: str,
                            max_context_tokens: int = 80000) -> str:
    """
    Generate an optimized prompt with loaded context.

    This is designed to maximize the useful context within Claude's limits.
    """
    loaded_context = context_manager.get_context_for_session(
        max_tokens=max_context_tokens
    )

    prompt = f"""You are resuming work on an ongoing project. Here is the context from previous sessions:

{loaded_context}

=== CURRENT REQUEST ===
{user_request}

Please continue from where you left off, using the context above to inform your response."""

    return prompt
