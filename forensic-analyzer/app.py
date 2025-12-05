"""
Forensic Analyzer with Google Drive Context Management

This Flask application provides:
1. Audio/video transcription via Deepgram
2. Behavioral analysis via Claude AI
3. Google Drive integration for context persistence
4. Session management to overcome context window limitations
"""

from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import requests
import os
import json
import hashlib
import datetime
from werkzeug.utils import secure_filename
from functools import wraps

# Import our Google Drive context management system
from google_drive_context import (
    GoogleDriveAuth, GoogleDriveStorage, ContextManager,
    SessionManager, ContextChunk, generate_context_prompt
)

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500MB
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', os.urandom(24).hex())

# Google OAuth Configuration (set these in environment variables)
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '')
GOOGLE_REDIRECT_URI = os.environ.get('GOOGLE_REDIRECT_URI', 'http://localhost:5000/oauth/callback')

# Store auth instances per session (in production, use Redis or database)
_auth_instances = {}
_context_managers = {}

DECEPTION_PATTERNS = """CLETO DECEPTION PATTERNS (July 18, 2025):
1. Timeline Fabrication: Calls police AFTER deploying pepper spray
2. Contact Point Shifting: Shoulder → Arm (narrative reconstruction)
3. Narrative Framing: Pre-emptive "Criminal Trespass" positioning
4. Character Bolstering: Authority/compassion emphasis
5. False Witness Invention: Non-present corroborating witnesses
6. Reactive Pivoting: "Oh he called you?" → immediate narrative shift
7. Escalation Minimization: Admits sign-touching but reframes victim
8. Post-Incident Control: Updates record proactively for liability mitigation
9. Authority-Seeking Pattern: Quasi-law enforcement despite disqualifying background"""


def get_session_id():
    """Get or create a session ID."""
    if 'session_id' not in session:
        session['session_id'] = hashlib.md5(os.urandom(16)).hexdigest()
    return session['session_id']


def get_auth_instance():
    """Get the GoogleDriveAuth instance for the current session."""
    session_id = get_session_id()
    if session_id not in _auth_instances:
        _auth_instances[session_id] = GoogleDriveAuth(
            GOOGLE_CLIENT_ID,
            GOOGLE_CLIENT_SECRET,
            GOOGLE_REDIRECT_URI
        )
    return _auth_instances[session_id]


def get_context_manager(project_id=None):
    """Get the ContextManager for the current session."""
    session_id = get_session_id()
    key = f"{session_id}:{project_id}" if project_id else session_id

    if key not in _context_managers:
        auth = get_auth_instance()
        if not auth.access_token:
            return None
        storage = GoogleDriveStorage(auth)
        _context_managers[key] = ContextManager(storage, project_id)

    return _context_managers[key]


def requires_google_auth(f):
    """Decorator to require Google Drive authentication."""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = get_auth_instance()
        if not auth.access_token:
            return jsonify({'error': 'Google Drive not connected', 'needs_auth': True}), 401
        return f(*args, **kwargs)
    return decorated


# ============================================
# Original Forensic Analysis Endpoints
# ============================================

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/transcribe', methods=['POST'])
def transcribe():
    try:
        if 'file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400

        file = request.files['file']
        deepgram_key = request.form.get('deepgram_key')

        if not deepgram_key:
            return jsonify({'error': 'No Deepgram key provided'}), 400

        headers = {'Authorization': f'Token {deepgram_key}'}
        files = {'file': (file.filename, file.stream, file.content_type)}

        response = requests.post(
            'https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true',
            headers=headers,
            files=files,
            timeout=300
        )

        if response.status_code != 200:
            return jsonify({'error': f'Deepgram error: {response.status_code}'}), 400

        data = response.json()
        transcript = data.get('results', {}).get('channels', [{}])[0].get('alternatives', [{}])[0].get('transcript', '')

        if not transcript:
            return jsonify({'error': 'No transcript returned'}), 400

        # Auto-save to context if Google Drive is connected
        try:
            ctx = get_context_manager()
            if ctx:
                ctx.add_context(
                    content=transcript,
                    context_type='transcript',
                    summary=f"Transcript from {file.filename}"
                )
        except Exception:
            pass  # Don't fail if context save fails

        return jsonify({'transcript': transcript, 'success': True})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/analyze', methods=['POST'])
def analyze():
    try:
        data = request.json
        transcript = data.get('transcript')
        use_context = data.get('use_context', False)
        anthropic_key = data.get('anthropic_key')

        if not transcript:
            return jsonify({'error': 'No transcript provided'}), 400

        # Build the analysis prompt
        base_prompt = f"""Expert forensic behavioral analyst. Known deception patterns:
{DECEPTION_PATTERNS}

Analyze this transcript for: 1) Deception indicators 2) Timeline issues 3) Narrative shifts 4) Contact point inconsistencies 5) Character bolstering 6) False witnesses 7) Defensive pivoting 8) Pattern matching 9) Credibility rating (1-10).

TRANSCRIPT:
{transcript}

Format for expert witness testimony with specific citations."""

        # If context is requested and available, enhance the prompt
        if use_context:
            try:
                ctx = get_context_manager()
                if ctx:
                    full_prompt = generate_context_prompt(ctx, base_prompt)
                else:
                    full_prompt = base_prompt
            except Exception:
                full_prompt = base_prompt
        else:
            full_prompt = base_prompt

        headers = {'Content-Type': 'application/json'}
        if anthropic_key:
            headers['x-api-key'] = anthropic_key
            headers['anthropic-version'] = '2023-06-01'

        response = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers=headers,
            json={
                'model': 'claude-sonnet-4-20250514',
                'max_tokens': 4000,
                'messages': [{
                    'role': 'user',
                    'content': full_prompt
                }]
            },
            timeout=120
        )

        if response.status_code != 200:
            return jsonify({'error': f'Claude error: {response.status_code} - {response.text}'}), 400

        analysis = response.json()['content'][0]['text']

        # Auto-save analysis to context
        try:
            ctx = get_context_manager()
            if ctx:
                ctx.add_context(
                    content=analysis,
                    context_type='analysis',
                    summary=f"Behavioral analysis completed at {datetime.datetime.now().isoformat()}"
                )
        except Exception:
            pass

        return jsonify({'analysis': analysis, 'success': True})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/report', methods=['POST'])
def generate_report():
    try:
        data = request.json
        analysis = data.get('analysis')
        anthropic_key = data.get('anthropic_key')

        if not analysis:
            return jsonify({'error': 'No analysis provided'}), 400

        headers = {'Content-Type': 'application/json'}
        if anthropic_key:
            headers['x-api-key'] = anthropic_key
            headers['anthropic-version'] = '2023-06-01'

        response = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers=headers,
            json={
                'model': 'claude-sonnet-4-20250514',
                'max_tokens': 3000,
                'messages': [{
                    'role': 'user',
                    'content': f"""Create LITIGATION-READY EXPERT REPORT for deposition/trial testimony.

Format:
1) EXECUTIVE SUMMARY (100 words) - Overall credibility assessment
2) CRITICAL FINDINGS (3-5 bullets) - Specific deceptions and red flags
3) COMPARISON TO JULY 18 STATEMENTS - Inconsistencies and pattern evolution
4) CREDIBILITY RATING - Score with reasoning
5) EXPERT CONCLUSION - Statement suitable for under-oath testimony

ANALYSIS:
{analysis}"""
                }]
            },
            timeout=60
        )

        if response.status_code != 200:
            return jsonify({'error': f'Claude error: {response.status_code}'}), 400

        report = response.json()['content'][0]['text']

        # Auto-save report to context
        try:
            ctx = get_context_manager()
            if ctx:
                ctx.add_context(
                    content=report,
                    context_type='report',
                    summary=f"Expert report generated at {datetime.datetime.now().isoformat()}"
                )
        except Exception:
            pass

        return jsonify({'report': report, 'success': True})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# Google Drive Authentication Endpoints
# ============================================

@app.route('/api/google/status')
def google_status():
    """Check Google Drive connection status."""
    auth = get_auth_instance()
    connected = bool(auth.access_token)

    project_info = None
    if connected:
        try:
            ctx = get_context_manager()
            if ctx:
                project_info = ctx.get_session_state()
        except Exception:
            pass

    return jsonify({
        'connected': connected,
        'configured': bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
        'project': project_info
    })


@app.route('/api/google/auth-url')
def google_auth_url():
    """Get the Google OAuth authorization URL."""
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        return jsonify({
            'error': 'Google OAuth not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET environment variables.'
        }), 400

    auth = get_auth_instance()
    state = get_session_id()
    auth_url = auth.get_auth_url(state)

    return jsonify({'auth_url': auth_url})


@app.route('/oauth/callback')
def oauth_callback():
    """Handle Google OAuth callback."""
    code = request.args.get('code')
    error = request.args.get('error')

    if error:
        return redirect(f'/?error={error}')

    if not code:
        return redirect('/?error=no_code')

    try:
        auth = get_auth_instance()
        tokens = auth.exchange_code(code)

        # Store tokens in session for persistence
        session['google_tokens'] = {
            'access_token': tokens.get('access_token'),
            'refresh_token': tokens.get('refresh_token'),
            'expires_in': tokens.get('expires_in', 3600)
        }

        return redirect('/?google_connected=true')

    except Exception as e:
        return redirect(f'/?error={str(e)}')


@app.route('/api/google/disconnect', methods=['POST'])
def google_disconnect():
    """Disconnect Google Drive."""
    session_id = get_session_id()

    if session_id in _auth_instances:
        del _auth_instances[session_id]

    # Remove context managers for this session
    keys_to_remove = [k for k in _context_managers if k.startswith(session_id)]
    for key in keys_to_remove:
        del _context_managers[key]

    if 'google_tokens' in session:
        del session['google_tokens']

    return jsonify({'success': True})


# ============================================
# Context Management Endpoints
# ============================================

@app.route('/api/context/projects')
@requires_google_auth
def list_projects():
    """List all available projects in Google Drive."""
    try:
        auth = get_auth_instance()
        storage = GoogleDriveStorage(auth)
        projects = ContextManager.list_projects(storage)

        return jsonify({'projects': projects})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/context/project', methods=['POST'])
@requires_google_auth
def create_or_load_project():
    """Create a new project or load an existing one."""
    try:
        data = request.json
        project_id = data.get('project_id')

        ctx = get_context_manager(project_id)

        return jsonify({
            'success': True,
            'project': ctx.get_session_state()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/context/add', methods=['POST'])
@requires_google_auth
def add_context():
    """Add content to the current project's context."""
    try:
        data = request.json
        content = data.get('content')
        context_type = data.get('type', 'general')
        summary = data.get('summary')
        project_id = data.get('project_id')

        if not content:
            return jsonify({'error': 'No content provided'}), 400

        ctx = get_context_manager(project_id)
        chunk_ids = ctx.add_context(content, context_type, summary)

        return jsonify({
            'success': True,
            'chunks_created': chunk_ids,
            'project_state': ctx.get_session_state()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/context/load')
@requires_google_auth
def load_context():
    """Load context for the current session."""
    try:
        project_id = request.args.get('project_id')
        max_tokens = int(request.args.get('max_tokens', 80000))

        ctx = get_context_manager(project_id)
        context = ctx.get_context_for_session(max_tokens=max_tokens)

        return jsonify({
            'success': True,
            'context': context,
            'project_state': ctx.get_session_state()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/context/metadata', methods=['POST'])
@requires_google_auth
def update_metadata():
    """Update project metadata."""
    try:
        data = request.json
        key = data.get('key')
        value = data.get('value')
        project_id = data.get('project_id')

        if not key:
            return jsonify({'error': 'No key provided'}), 400

        ctx = get_context_manager(project_id)
        ctx.update_metadata(key, value)

        return jsonify({
            'success': True,
            'project_state': ctx.get_session_state()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# Session Management Endpoints
# ============================================

@app.route('/api/sessions')
@requires_google_auth
def list_sessions():
    """List all saved sessions."""
    try:
        auth = get_auth_instance()
        storage = GoogleDriveStorage(auth)
        session_mgr = SessionManager(storage)
        sessions = session_mgr.list_sessions()

        return jsonify({'sessions': sessions})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sessions/save', methods=['POST'])
@requires_google_auth
def save_session():
    """Save the current session state."""
    try:
        data = request.json
        session_name = data.get('name', f'session_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}')
        description = data.get('description', '')

        auth = get_auth_instance()
        storage = GoogleDriveStorage(auth)
        session_mgr = SessionManager(storage)

        # Get current project state
        ctx = get_context_manager()
        project_state = ctx.get_session_state() if ctx else {}

        session_data = {
            'project_id': project_state.get('project_id'),
            'description': description,
            'project_state': project_state,
            'custom_data': data.get('custom_data', {})
        }

        session_id = session_mgr.save_session(session_name, session_data)

        return jsonify({
            'success': True,
            'session_id': session_id
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sessions/load/<session_id>')
@requires_google_auth
def load_session(session_id):
    """Load a saved session."""
    try:
        auth = get_auth_instance()
        storage = GoogleDriveStorage(auth)
        session_mgr = SessionManager(storage)

        session_data = session_mgr.load_session(session_id)

        if not session_data:
            return jsonify({'error': 'Session not found'}), 404

        # Load the associated project
        project_id = session_data.get('project_id')
        if project_id:
            ctx = get_context_manager(project_id)
            session_data['loaded_context'] = ctx.get_context_for_session()

        return jsonify({
            'success': True,
            'session': session_data
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sessions/branch', methods=['POST'])
@requires_google_auth
def branch_session():
    """Create a new branch from an existing session."""
    try:
        data = request.json
        from_session = data.get('from_session')
        new_name = data.get('new_name')
        description = data.get('description', 'Branched session')

        if not from_session or not new_name:
            return jsonify({'error': 'from_session and new_name required'}), 400

        auth = get_auth_instance()
        storage = GoogleDriveStorage(auth)
        session_mgr = SessionManager(storage)

        new_session_id = session_mgr.create_branch(from_session, new_name, description)

        if not new_session_id:
            return jsonify({'error': 'Source session not found'}), 404

        return jsonify({
            'success': True,
            'session_id': new_session_id
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# Enhanced Analysis with Context
# ============================================

@app.route('/api/analyze-with-context', methods=['POST'])
@requires_google_auth
def analyze_with_context():
    """
    Perform analysis with full context from previous sessions.
    This is the key endpoint for overcoming context limitations.
    """
    try:
        data = request.json
        transcript = data.get('transcript')
        project_id = data.get('project_id')
        anthropic_key = data.get('anthropic_key')
        max_context_tokens = int(data.get('max_context_tokens', 80000))

        if not transcript:
            return jsonify({'error': 'No transcript provided'}), 400

        # Get context manager and load previous context
        ctx = get_context_manager(project_id)
        previous_context = ctx.get_context_for_session(max_tokens=max_context_tokens)

        # Build the enhanced prompt
        enhanced_prompt = f"""You are an expert forensic behavioral analyst continuing work on an ongoing case.

=== PREVIOUS ANALYSIS CONTEXT ===
{previous_context if previous_context else "No previous context available."}

=== KNOWN DECEPTION PATTERNS ===
{DECEPTION_PATTERNS}

=== NEW TRANSCRIPT TO ANALYZE ===
{transcript}

=== INSTRUCTIONS ===
Using the context from previous analyses above, analyze this new transcript for:
1) Deception indicators (compare with previously identified patterns)
2) Timeline issues (cross-reference with known timeline)
3) Narrative shifts (note changes from previous statements)
4) Contact point inconsistencies
5) Character bolstering
6) False witnesses
7) Defensive pivoting
8) Pattern matching (especially with CLETO patterns)
9) Credibility rating (1-10)

Format for expert witness testimony with specific citations. Reference relevant findings from previous analyses when applicable."""

        headers = {'Content-Type': 'application/json'}
        if anthropic_key:
            headers['x-api-key'] = anthropic_key
            headers['anthropic-version'] = '2023-06-01'

        response = requests.post(
            'https://api.anthropic.com/v1/messages',
            headers=headers,
            json={
                'model': 'claude-sonnet-4-20250514',
                'max_tokens': 4000,
                'messages': [{
                    'role': 'user',
                    'content': enhanced_prompt
                }]
            },
            timeout=120
        )

        if response.status_code != 200:
            return jsonify({'error': f'Claude error: {response.status_code}'}), 400

        analysis = response.json()['content'][0]['text']

        # Save the new analysis to context
        ctx.add_context(
            content=f"TRANSCRIPT:\n{transcript}\n\nANALYSIS:\n{analysis}",
            context_type='analysis',
            summary=f"Analysis with context at {datetime.datetime.now().isoformat()}"
        )

        return jsonify({
            'analysis': analysis,
            'success': True,
            'context_used': bool(previous_context),
            'project_state': ctx.get_session_state()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# Startup: Restore tokens from session
# ============================================

@app.before_request
def restore_google_tokens():
    """Restore Google tokens from session if available."""
    if 'google_tokens' in session:
        auth = get_auth_instance()
        if not auth.access_token:
            tokens = session['google_tokens']
            auth.set_tokens(
                tokens.get('access_token'),
                tokens.get('refresh_token'),
                tokens.get('expires_in', 3600)
            )


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
