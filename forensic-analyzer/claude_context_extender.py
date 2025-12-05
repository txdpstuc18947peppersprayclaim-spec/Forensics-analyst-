"""
Claude Context Extender - Unlimited Context via Google Drive

This standalone tool extends Claude's context window by storing conversation
history, project context, and session state in Google Drive. Use this to:

1. Never lose context when starting new Claude chats
2. Resume complex projects across multiple sessions
3. Store unlimited amounts of context (chunked and summarized)
4. Provide Claude with relevant historical context automatically

USAGE:
------
1. Set up Google OAuth credentials (see SETUP section below)
2. Run this script to connect your Google Drive
3. Copy the generated "context prompt" to paste into Claude
4. Save your Claude responses back to extend context

SETUP:
------
1. Go to https://console.cloud.google.com/
2. Create a new project or select existing
3. Enable Google Drive API
4. Create OAuth 2.0 credentials (Desktop app type)
5. Download client_secret.json to this directory
6. Run: python claude_context_extender.py --setup
"""

import os
import sys
import json
import argparse
import hashlib
import datetime
from pathlib import Path

# Try to import the google drive context module
try:
    from google_drive_context import (
        GoogleDriveAuth, GoogleDriveStorage, ContextManager,
        SessionManager, ContextChunk
    )
    DRIVE_AVAILABLE = True
except ImportError:
    DRIVE_AVAILABLE = False


# Configuration
CONFIG_FILE = Path.home() / '.claude_context_config.json'
TOKEN_FILE = Path.home() / '.claude_context_tokens.json'


class ClaudeContextExtender:
    """
    Main class for extending Claude's context window using Google Drive.

    This tool helps you overcome Claude's context limitations by:
    - Storing your conversation history in Google Drive
    - Creating intelligent summaries of past conversations
    - Loading relevant context for new Claude sessions
    - Tracking project state across multiple chats
    """

    def __init__(self, client_id: str = None, client_secret: str = None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.auth = None
        self.storage = None
        self.context_manager = None
        self.session_manager = None

        self._load_config()
        self._load_tokens()

    def _load_config(self):
        """Load configuration from file."""
        if CONFIG_FILE.exists():
            config = json.loads(CONFIG_FILE.read_text())
            self.client_id = self.client_id or config.get('client_id')
            self.client_secret = self.client_secret or config.get('client_secret')

    def _save_config(self):
        """Save configuration to file."""
        config = {
            'client_id': self.client_id,
            'client_secret': self.client_secret
        }
        CONFIG_FILE.write_text(json.dumps(config, indent=2))
        print(f"Configuration saved to {CONFIG_FILE}")

    def _load_tokens(self):
        """Load saved tokens."""
        if TOKEN_FILE.exists() and self.client_id and self.client_secret:
            tokens = json.loads(TOKEN_FILE.read_text())
            self.auth = GoogleDriveAuth(
                self.client_id,
                self.client_secret,
                'urn:ietf:wg:oauth:2.0:oob'  # Desktop app redirect
            )
            self.auth.set_tokens(
                tokens.get('access_token'),
                tokens.get('refresh_token'),
                tokens.get('expires_in', 3600)
            )
            self._init_managers()

    def _save_tokens(self):
        """Save tokens to file."""
        if self.auth and self.auth.access_token:
            tokens = {
                'access_token': self.auth.access_token,
                'refresh_token': self.auth.refresh_token,
                'expires_in': 3600
            }
            TOKEN_FILE.write_text(json.dumps(tokens, indent=2))
            # Set restrictive permissions
            TOKEN_FILE.chmod(0o600)

    def _init_managers(self):
        """Initialize storage and context managers."""
        if self.auth and self.auth.access_token:
            self.storage = GoogleDriveStorage(self.auth)
            self.context_manager = ContextManager(self.storage)
            self.session_manager = SessionManager(self.storage)

    def setup(self):
        """Interactive setup for Google Drive connection."""
        print("\n" + "="*60)
        print("Claude Context Extender - Setup")
        print("="*60)

        print("\nThis tool will connect to your Google Drive to store")
        print("conversation context, allowing you to extend Claude's")
        print("context window indefinitely.")

        print("\n--- Step 1: Google Cloud Credentials ---")
        print("You need OAuth 2.0 credentials from Google Cloud Console.")
        print("See: https://console.cloud.google.com/apis/credentials")

        if not self.client_id:
            self.client_id = input("\nEnter your Client ID: ").strip()
        if not self.client_secret:
            self.client_secret = input("Enter your Client Secret: ").strip()

        self._save_config()

        print("\n--- Step 2: Google Authorization ---")
        self.auth = GoogleDriveAuth(
            self.client_id,
            self.client_secret,
            'urn:ietf:wg:oauth:2.0:oob'
        )

        auth_url = self.auth.get_auth_url()
        print("\nOpen this URL in your browser:")
        print(auth_url)
        print("\nAfter authorizing, paste the code here:")
        code = input("Authorization code: ").strip()

        try:
            self.auth.exchange_code(code)
            self._save_tokens()
            self._init_managers()
            print("\n SUCCESS! Google Drive connected.")
            print(f"Context will be stored in folder: {self.storage.FOLDER_NAME}")
        except Exception as e:
            print(f"\n ERROR: {e}")
            return False

        return True

    def is_connected(self) -> bool:
        """Check if connected to Google Drive."""
        return self.context_manager is not None

    def save_conversation(self, user_message: str, claude_response: str,
                          context_type: str = 'conversation'):
        """
        Save a conversation exchange to context.

        Args:
            user_message: What you said to Claude
            claude_response: Claude's response
            context_type: Type label (conversation, analysis, code, etc.)
        """
        if not self.is_connected():
            raise Exception("Not connected to Google Drive. Run setup first.")

        timestamp = datetime.datetime.now().isoformat()
        content = f"""[{timestamp}]
USER: {user_message}

CLAUDE: {claude_response}
"""

        # Create a summary for efficient loading
        summary = f"[{context_type}] User asked about: {user_message[:100]}..."

        chunk_ids = self.context_manager.add_context(
            content=content,
            context_type=context_type,
            summary=summary
        )

        print(f"Saved conversation chunk(s): {chunk_ids}")
        return chunk_ids

    def save_content(self, content: str, context_type: str = 'notes',
                     summary: str = None):
        """
        Save any content to context (notes, code, documents, etc.)

        Args:
            content: The content to save
            context_type: Type label (notes, code, document, etc.)
            summary: Optional custom summary
        """
        if not self.is_connected():
            raise Exception("Not connected to Google Drive. Run setup first.")

        chunk_ids = self.context_manager.add_context(
            content=content,
            context_type=context_type,
            summary=summary
        )

        print(f"Saved content chunk(s): {chunk_ids}")
        return chunk_ids

    def get_context_prompt(self, max_tokens: int = 80000,
                           include_instructions: bool = True) -> str:
        """
        Generate a prompt with loaded context for a new Claude session.

        This is what you paste into Claude at the start of a new chat
        to give it context from previous sessions.

        Args:
            max_tokens: Maximum context tokens to include
            include_instructions: Include instructions for Claude

        Returns:
            A formatted prompt string to paste into Claude
        """
        if not self.is_connected():
            raise Exception("Not connected to Google Drive. Run setup first.")

        context = self.context_manager.get_context_for_session(
            max_tokens=max_tokens
        )

        if include_instructions:
            prompt = f"""You are resuming work on an ongoing project. Here is context from previous sessions stored in my external memory system:

{context}

=== INSTRUCTIONS ===
- The context above contains summaries of older work and full content of recent work
- Reference this context when relevant to my questions
- If I mention something that should be in context but isn't shown, ask me to reload it
- Help me continue where we left off

=== READY FOR NEW INPUT ===
"""
        else:
            prompt = context

        return prompt

    def get_stats(self) -> dict:
        """Get current context statistics."""
        if not self.is_connected():
            return {'connected': False}

        state = self.context_manager.get_session_state()
        return {
            'connected': True,
            'project_id': state.get('project_id'),
            'chunk_count': state.get('chunk_count', 0),
            'total_tokens': state.get('total_tokens', 0),
            'chunk_types': state.get('chunk_types', []),
            'last_updated': state.get('last_updated')
        }

    def list_projects(self) -> list:
        """List all saved projects."""
        if not self.is_connected():
            return []

        return ContextManager.list_projects(self.storage)

    def switch_project(self, project_id: str):
        """Switch to a different project."""
        if not self.is_connected():
            raise Exception("Not connected to Google Drive. Run setup first.")

        self.context_manager = ContextManager(self.storage, project_id)
        print(f"Switched to project: {project_id}")

    def save_session(self, name: str, description: str = ''):
        """Save current session state."""
        if not self.is_connected():
            raise Exception("Not connected to Google Drive. Run setup first.")

        session_data = {
            'project_id': self.context_manager.project_id,
            'description': description,
            'stats': self.get_stats()
        }

        session_id = self.session_manager.save_session(name, session_data)
        print(f"Session saved: {session_id}")
        return session_id

    def list_sessions(self) -> list:
        """List all saved sessions."""
        if not self.is_connected():
            return []

        return self.session_manager.list_sessions()


def interactive_mode(extender: ClaudeContextExtender):
    """Run in interactive mode for easy context management."""
    print("\n" + "="*60)
    print("Claude Context Extender - Interactive Mode")
    print("="*60)

    if not extender.is_connected():
        print("\nNot connected to Google Drive.")
        if input("Run setup now? (y/n): ").lower() == 'y':
            if not extender.setup():
                return
        else:
            return

    stats = extender.get_stats()
    print(f"\nConnected! Project: {stats['project_id']}")
    print(f"Context: {stats['chunk_count']} chunks, ~{stats['total_tokens']} tokens")

    while True:
        print("\n--- Menu ---")
        print("1. Get context prompt (paste into Claude)")
        print("2. Save conversation")
        print("3. Save notes/content")
        print("4. View stats")
        print("5. List projects")
        print("6. Switch project")
        print("7. Save session")
        print("8. Exit")

        choice = input("\nChoice: ").strip()

        if choice == '1':
            max_tokens = input("Max tokens (default 80000): ").strip()
            max_tokens = int(max_tokens) if max_tokens else 80000

            prompt = extender.get_context_prompt(max_tokens)
            print("\n" + "="*60)
            print("COPY THIS INTO CLAUDE:")
            print("="*60)
            print(prompt)
            print("="*60)

            # Also save to file for easy copying
            Path('context_prompt.txt').write_text(prompt)
            print("\nAlso saved to: context_prompt.txt")

        elif choice == '2':
            print("\nPaste your message to Claude (end with empty line):")
            user_lines = []
            while True:
                line = input()
                if line == '':
                    break
                user_lines.append(line)
            user_message = '\n'.join(user_lines)

            print("\nPaste Claude's response (end with empty line):")
            claude_lines = []
            while True:
                line = input()
                if line == '':
                    break
                claude_lines.append(line)
            claude_response = '\n'.join(claude_lines)

            context_type = input("Context type (conversation/code/analysis): ").strip() or 'conversation'
            extender.save_conversation(user_message, claude_response, context_type)

        elif choice == '3':
            print("\nPaste content to save (end with empty line):")
            lines = []
            while True:
                line = input()
                if line == '':
                    break
                lines.append(line)
            content = '\n'.join(lines)

            context_type = input("Context type (notes/code/document): ").strip() or 'notes'
            summary = input("Brief summary (optional): ").strip() or None
            extender.save_content(content, context_type, summary)

        elif choice == '4':
            stats = extender.get_stats()
            print(f"\nProject: {stats['project_id']}")
            print(f"Chunks: {stats['chunk_count']}")
            print(f"Est. Tokens: {stats['total_tokens']}")
            print(f"Types: {', '.join(stats['chunk_types'])}")
            print(f"Last Updated: {stats['last_updated']}")

        elif choice == '5':
            projects = extender.list_projects()
            if projects:
                print("\nProjects:")
                for p in projects:
                    print(f"  - {p['project_id']} ({p['chunk_count']} chunks, {p['total_tokens']} tokens)")
            else:
                print("\nNo projects found.")

        elif choice == '6':
            project_id = input("Project ID (or new name): ").strip()
            if project_id:
                extender.switch_project(project_id)

        elif choice == '7':
            name = input("Session name: ").strip()
            desc = input("Description: ").strip()
            if name:
                extender.save_session(name, desc)

        elif choice == '8':
            print("\nGoodbye!")
            break


def main():
    parser = argparse.ArgumentParser(
        description='Extend Claude\'s context window using Google Drive storage'
    )
    parser.add_argument('--setup', action='store_true',
                        help='Run initial setup')
    parser.add_argument('--interactive', '-i', action='store_true',
                        help='Run in interactive mode')
    parser.add_argument('--get-prompt', action='store_true',
                        help='Get context prompt for Claude')
    parser.add_argument('--max-tokens', type=int, default=80000,
                        help='Max tokens for context prompt')
    parser.add_argument('--save', type=str,
                        help='Save content from file to context')
    parser.add_argument('--type', type=str, default='notes',
                        help='Content type for --save')
    parser.add_argument('--stats', action='store_true',
                        help='Show context statistics')
    parser.add_argument('--client-id', type=str,
                        help='Google OAuth Client ID')
    parser.add_argument('--client-secret', type=str,
                        help='Google OAuth Client Secret')

    args = parser.parse_args()

    if not DRIVE_AVAILABLE:
        print("ERROR: google_drive_context module not found.")
        print("Make sure google_drive_context.py is in the same directory.")
        sys.exit(1)

    extender = ClaudeContextExtender(
        client_id=args.client_id,
        client_secret=args.client_secret
    )

    if args.setup:
        extender.setup()

    elif args.interactive or (not any([args.get_prompt, args.save, args.stats])):
        interactive_mode(extender)

    elif args.get_prompt:
        if not extender.is_connected():
            print("Not connected. Run with --setup first.")
            sys.exit(1)
        prompt = extender.get_context_prompt(args.max_tokens)
        print(prompt)

    elif args.save:
        if not extender.is_connected():
            print("Not connected. Run with --setup first.")
            sys.exit(1)
        content = Path(args.save).read_text()
        extender.save_content(content, args.type)

    elif args.stats:
        stats = extender.get_stats()
        if stats['connected']:
            print(json.dumps(stats, indent=2))
        else:
            print("Not connected. Run with --setup first.")


if __name__ == '__main__':
    main()
