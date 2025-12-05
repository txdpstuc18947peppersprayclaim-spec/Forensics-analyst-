# Claude Context Extender - Setup Guide

## Overview

This tool solves the problem of Claude's context window limitations by using Google Drive as external memory storage. It allows you to:

- **Never lose context** - All conversations and context are saved to Google Drive
- **Resume any session** - Pick up exactly where you left off, even after 58 restarts
- **Unlimited context** - Store as much context as you need, intelligently chunked and summarized
- **Cross-session memory** - Claude can reference previous conversations and analyses

## How It Works

1. **Chunking**: Large content is split into manageable chunks (~2000 tokens each)
2. **Summarization**: Each chunk gets a summary for efficient loading
3. **Smart Loading**: Recent chunks load in full, older chunks as summaries
4. **Context Prompt**: Generates a prompt you paste into Claude with all relevant context

## Quick Start

### Option 1: Web Interface (Forensic Analyzer)

1. Deploy the application to Render.com (see DEPLOYMENT_GUIDE.txt)
2. Set environment variables:
   ```
   GOOGLE_CLIENT_ID=your-client-id
   GOOGLE_CLIENT_SECRET=your-client-secret
   GOOGLE_REDIRECT_URI=https://your-app.onrender.com/oauth/callback
   SECRET_KEY=random-secure-string
   ```
3. Click "Connect Google Drive" in the app
4. Your analyses will auto-save to Drive
5. Use the "Context" and "Sessions" tabs to manage your saved work

### Option 2: Command Line Tool (For Any Claude Chat)

1. Set up Google OAuth (see below)
2. Run the interactive setup:
   ```bash
   python claude_context_extender.py --setup
   ```
3. Use the interactive menu:
   ```bash
   python claude_context_extender.py -i
   ```

## Google OAuth Setup

### Step 1: Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or use existing)
3. Note your Project ID

### Step 2: Enable Google Drive API

1. Go to **APIs & Services** > **Library**
2. Search for "Google Drive API"
3. Click **Enable**

### Step 3: Create OAuth Credentials

1. Go to **APIs & Services** > **Credentials**
2. Click **Create Credentials** > **OAuth client ID**
3. If prompted, configure the OAuth consent screen:
   - User Type: External (or Internal for Workspace)
   - App name: "Claude Context Extender"
   - User support email: Your email
   - Developer contact: Your email
   - Scopes: Add `drive.file` and `drive.appdata`
4. Create OAuth client ID:
   - **For Web App**: Application type = Web application
     - Add redirect URI: `https://your-app.onrender.com/oauth/callback`
   - **For CLI Tool**: Application type = Desktop app
5. Download the credentials or copy Client ID and Secret

### Step 4: Set Environment Variables

For the web app, set these in your hosting platform (Render, Heroku, etc.):

```bash
GOOGLE_CLIENT_ID=123456789-abcdefg.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-xxxxxxxxxxxx
GOOGLE_REDIRECT_URI=https://your-app.onrender.com/oauth/callback
SECRET_KEY=generate-a-random-string-here
```

For the CLI tool, run `--setup` and enter when prompted.

## Using the Context Extender

### Saving Context

**Web App**: Context is automatically saved when you:
- Complete a transcription
- Run an analysis
- Generate a report

**CLI Tool**:
```bash
# Interactive mode
python claude_context_extender.py -i
# Then select "Save conversation" or "Save notes"

# Or save from file
python claude_context_extender.py --save my_notes.txt --type notes
```

### Loading Context into Claude

1. Get the context prompt:
   ```bash
   python claude_context_extender.py --get-prompt > context.txt
   ```
2. Start a new Claude chat
3. Paste the contents of `context.txt` as your first message
4. Claude now has all your previous context!

### Managing Projects

Create separate projects for different cases/tasks:

```bash
# In interactive mode:
# Select "Switch project" and enter a new name
# Each project has its own isolated context
```

### Saving Sessions

Save snapshots of your work:

```bash
# In interactive mode:
# Select "Save session"
# Name it something memorable like "July18-Analysis-v2"
```

## Typical Workflow

1. **Start new Claude chat**
2. **Paste context prompt** (from tool or web app's Context tab)
3. **Have your conversation** with full context
4. **Save important exchanges** back to Drive
5. **Next time**: Repeat from step 1 - Claude will remember everything!

## Context Token Budget

Claude's context window is approximately 200K tokens. The tool manages this by:

- **Recent chunks** (last 3): Full content loaded (~6000 tokens)
- **Older chunks**: Summaries only (~200 tokens each)
- **Project metadata**: Important state info (~500 tokens)
- **Reserved for response**: ~10000 tokens

This means you can store unlimited context but only load what fits!

## Troubleshooting

### "Google Drive not configured"
- Set the `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` environment variables

### "Token refresh failed"
- Re-authenticate by clicking "Disconnect" then "Connect Google Drive"

### "Context not loading"
- Check that the project has saved chunks (view stats)
- Try loading with a smaller max_tokens value

### Context seems incomplete
- Increase max_tokens when getting the prompt
- Check which chunk types are included

## Files Created

The tool creates these files in your Google Drive:

```
ForensicAnalyzer_Context/
├── project_XXXXXXXX_manifest.json   # Project index
├── project_XXXXXXXX_chunk_ABC.json  # Context chunks
├── session_NAME.json                # Saved sessions
└── ...
```

## API Endpoints (Web App)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/google/status` | GET | Check connection status |
| `/api/google/auth-url` | GET | Get OAuth URL |
| `/oauth/callback` | GET | OAuth callback handler |
| `/api/context/projects` | GET | List all projects |
| `/api/context/add` | POST | Add context chunk |
| `/api/context/load` | GET | Load context for session |
| `/api/sessions` | GET | List saved sessions |
| `/api/sessions/save` | POST | Save current session |
| `/api/sessions/load/<id>` | GET | Load a session |
| `/api/analyze-with-context` | POST | Analyze with full context |

## Questions?

This tool was built to solve the frustration of losing context after 58+ restarts. If you have issues or suggestions, the code is fully open for modification.

---

**Remember**: The key is to save your conversations regularly and load context at the start of each new Claude chat. With this system, you'll never lose your work again!
