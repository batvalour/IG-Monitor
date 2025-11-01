# app.py - Main Flask application with Telegram Bot
import os
import json
import time
import requests
from flask import Flask, jsonify, request
from threading import Thread
from datetime import datetime

app = Flask(__name__)

# Configuration from environment variables
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID', '')
CHECK_INTERVAL = int(os.getenv('CHECK_INTERVAL', '600'))  # 10 minutes default

# In-memory storage (use database for production)
monitored_accounts = []
account_states = {}
authorized_users = []  # Store authorized chat IDs

def load_accounts():
    """Load accounts from environment or storage"""
    global monitored_accounts, authorized_users
    accounts = os.getenv('INSTAGRAM_ACCOUNTS', '').split(',')
    monitored_accounts = [acc.strip() for acc in accounts if acc.strip()]
    
    # Load authorized users
    if TELEGRAM_CHAT_ID:
        authorized_users = [TELEGRAM_CHAT_ID]
    print(f"Loaded {len(monitored_accounts)} accounts")

def save_accounts():
    """Save accounts (in production, use database)"""
    # For now, just log. In production, persist to database
    print(f"Current monitored accounts: {monitored_accounts}")

def check_instagram_account(username):
    """
    Enhanced Instagram account checker with multiple verification methods
    Returns: 'active', 'disabled', 'not_found', 'private', 'error', 'unknown'
    """
    try:
        # Method 1: Try Instagram's web API endpoint
        api_url = f"https://i.instagram.com/api/v1/users/web_profile_info/?username={username}"
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': '*/*',
            'Accept-Language': 'en-US,en;q=0.9',
            'X-IG-App-ID': '936619743392459',
            'X-Requested-With': 'XMLHttpRequest',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-origin',
        }
        
        session = requests.Session()
        
        # Try API endpoint first
        try:
            api_response = session.get(api_url, headers=headers, timeout=15)
            
            if api_response.status_code == 404:
                return 'not_found'
            
            if api_response.status_code == 200:
                try:
                    data = api_response.json()
                    if data.get('data') and data['data'].get('user'):
                        user = data['data']['user']
                        
                        # Check if account is private (but still active)
                        if user.get('is_private', False):
                            return 'private'
                        
                        # If we got user data, account is active
                        return 'active'
                except json.JSONDecodeError:
                    pass  # Fall through to HTML method
        except requests.exceptions.RequestException:
            pass  # Fall through to HTML method
        
        # Method 2: Fallback to HTML page scraping
        time.sleep(1)  # Small delay to avoid rate limiting
        
        html_url = f"https://www.instagram.com/{username}/"
        html_headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        }
        
        html_response = session.get(html_url, headers=html_headers, timeout=15, allow_redirects=True)
        
        # 404 means account doesn't exist
        if html_response.status_code == 404:
            return 'not_found'
        
        html_content = html_response.text
        html_lower = html_content.lower()
        
        # Check for explicit error/disabled messages
        disabled_indicators = [
            "sorry, this page isn't available",
            "the link you followed may be broken",
            "this page is not available",
            "page not found",
        ]
        
        for indicator in disabled_indicators:
            if indicator in html_lower:
                return 'disabled'
        
        # Check for private account (still active, just private)
        if "this account is private" in html_lower:
            return 'private'
        
        # Look for user data in the HTML (Instagram embeds JSON in script tags)
        # This is a strong indicator the account exists and is active
        if f'"username":"{username}"' in html_content or f'"username": "{username}"' in html_content:
            return 'active'
        
        # Look for GraphQL data structures (indicates active account)
        if 'edge_owner_to_timeline_media' in html_content or 'edge_followed_by' in html_content:
            return 'active'
        
        # Look for profile data
        if '"biography"' in html_content and '"full_name"' in html_content:
            return 'active'
        
        # If we got here with a 200 response but no clear indicators
        if html_response.status_code == 200:
            # Very short response might indicate error page
            if len(html_content) < 5000:
                return 'disabled'
            # Can't determine definitively
            return 'unknown'
        
        return 'unknown'
        
    except requests.exceptions.Timeout:
        print(f"⏱️ Timeout while checking @{username}")
        return 'error'
    except requests.exceptions.ConnectionError:
        print(f"🔌 Connection error while checking @{username}")
        return 'error'
    except requests.exceptions.RequestException as e:
        print(f"❌ Request error checking @{username}: {str(e)}")
        return 'error'
    except Exception as e:
        print(f"❌ Unexpected error checking @{username}: {str(e)}")
        return 'error'

def get_status_emoji(status):
    """Get emoji for status"""
    emoji_map = {
        'active': '✅',
        'private': '🔒',
        'disabled': '❌',
        'not_found': '🚫',
        'error': '⚠️',
        'unknown': '❓'
    }
    return emoji_map.get(status, '❓')

def send_telegram_message(message, chat_id=None):
    """Send notification via Telegram"""
    if not TELEGRAM_BOT_TOKEN:
        print("Telegram bot token not configured")
        return False
    
    target_chat_id = chat_id or TELEGRAM_CHAT_ID
    if not target_chat_id:
        print("No chat ID specified")
        return False
    
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            'chat_id': target_chat_id,
            'text': message,
            'parse_mode': 'HTML'
        }
        
        response = requests.post(url, json=payload, timeout=10)
        return response.status_code == 200
        
    except requests.exceptions.RequestException as e:
        print(f"Telegram error: {str(e)}")
        return False

def handle_telegram_command(chat_id, text, username):
    """Handle Telegram bot commands"""
    text = text.strip()
    
    # Authorize user if it's the first time
    if chat_id not in authorized_users:
        authorized_users.append(chat_id)
    
    if text.startswith('/start'):
        message = (
            "🤖 <b>Instagram Monitor Bot</b>\n\n"
            "Monitor Instagram accounts for status changes!\n\n"
            "<b>📋 Available Commands:</b>\n"
            "/add username - Add account to monitor\n"
            "/remove username - Remove account\n"
            "/list - Show all monitored accounts\n"
            "/check - Check all accounts now\n"
            "/status - Show current status\n"
            "/help - Show this message\n\n"
            "<b>💡 Quick Tip:</b>\n"
            "Just send a username to add it!\n\n"
            "<b>🔔 Status Types:</b>\n"
            "✅ Active - Account is active\n"
            "🔒 Private - Account is private (active)\n"
            "❌ Disabled - Account deactivated\n"
            "🚫 Not Found - Account doesn't exist\n"
            "⚠️ Error - Could not check\n"
            "❓ Unknown - Status unclear"
        )
        send_telegram_message(message, chat_id)
        
    elif text.startswith('/add '):
        account = text[5:].strip().replace('@', '').lower()
        if account and account not in monitored_accounts:
            monitored_accounts.append(account)
            save_accounts()
            
            # Do an immediate check
            send_telegram_message(f"⏳ Checking @{account}...", chat_id)
            status = check_instagram_account(account)
            account_states[account] = status
            emoji = get_status_emoji(status)
            
            send_telegram_message(
                f"✅ Added @{account} to monitoring!\n\n"
                f"Current Status: {emoji} {status.upper()}",
                chat_id
            )
        elif account in monitored_accounts:
            send_telegram_message(f"⚠️ @{account} is already being monitored!", chat_id)
        else:
            send_telegram_message("❌ Please provide a valid username!", chat_id)
            
    elif text.startswith('/remove '):
        account = text[8:].strip().replace('@', '').lower()
        if account in monitored_accounts:
            monitored_accounts.remove(account)
            if account in account_states:
                del account_states[account]
            save_accounts()
            send_telegram_message(f"✅ Removed @{account} from monitoring list!", chat_id)
        else:
            send_telegram_message(f"❌ @{account} is not in the monitoring list!", chat_id)
            
    elif text == '/list':
        if monitored_accounts:
            accounts_list = '\n'.join([
                f"{get_status_emoji(account_states.get(acc, 'unknown'))} @{acc} - <b>{account_states.get(acc, 'not checked yet').upper()}</b>" 
                for acc in monitored_accounts
            ])
            message = f"📋 <b>Monitored Accounts ({len(monitored_accounts)}):</b>\n\n{accounts_list}"
        else:
            message = "📋 No accounts being monitored yet!\n\nUse /add username to start monitoring."
        send_telegram_message(message, chat_id)
        
    elif text == '/check':
        if not monitored_accounts:
            send_telegram_message("❌ No accounts to check! Use /add username to add accounts.", chat_id)
            return
            
        send_telegram_message(f"🔍 Checking {len(monitored_accounts)} account(s)... This may take a moment.", chat_id)
        results = monitor_accounts()
        
        status_summary = '\n'.join([
            f"{get_status_emoji(r['status'])} @{r['username']}: <b>{r['status'].upper()}</b>" 
            for r in results
        ])
        message = f"✅ <b>Check Complete!</b>\n\n{status_summary}\n\n<i>Last checked: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>"
        send_telegram_message(message, chat_id)
        
    elif text == '/status':
        if account_states:
            status_list = '\n'.join([
                f"{get_status_emoji(status)} @{acc}: <b>{status.upper()}</b>" 
                for acc, status in account_states.items()
            ])
            message = f"📊 <b>Current Status:</b>\n\n{status_list}"
        else:
            message = "📊 No status data yet. Use /check to check accounts."
        send_telegram_message(message, chat_id)
        
    elif text == '/help':
        handle_telegram_command(chat_id, '/start', username)
        
    else:
        # If it's not a command, treat it as a username to add
        if not text.startswith('/'):
            account = text.replace('@', '').strip().lower()
            if account and account not in monitored_accounts:
                monitored_accounts.append(account)
                save_accounts()
                
                # Do an immediate check
                send_telegram_message(f"⏳ Checking @{account}...", chat_id)
                status = check_instagram_account(account)
                account_states[account] = status
                emoji = get_status_emoji(status)
                
                send_telegram_message(
                    f"✅ Added @{account} to monitoring!\n\n"
                    f"Current Status: {emoji} {status.upper()}",
                    chat_id
                )
            elif account in monitored_accounts:
                send_telegram_message(f"⚠️ @{account} is already being monitored!", chat_id)
        else:
            send_telegram_message("❌ Unknown command. Use /help to see available commands.", chat_id)

def monitor_accounts():
    """Monitor all accounts and send notifications on status change"""
    results = []
    
    for username in monitored_accounts:
        if not username.strip():
            continue
            
        username = username.strip().lower()
        print(f"🔍 Checking @{username}...")
        
        current_status = check_instagram_account(username)
        previous_status = account_states.get(username)
        
        print(f"   └─ Status: {current_status} (was: {previous_status})")
        
        # Notify ALL authorized users on status change
        # Don't alert on 'error' or first check (previous_status is None)
        if previous_status and previous_status != current_status and current_status != 'error':
            emoji = get_status_emoji(current_status)
            prev_emoji = get_status_emoji(previous_status)
            
            message = (
                f"🔔 <b>Instagram Status Change Alert</b>\n\n"
                f"<b>Account:</b> @{username}\n"
                f"<b>Previous:</b> {prev_emoji} {previous_status.upper()}\n"
                f"<b>Current:</b> {emoji} {current_status.upper()}\n\n"
                f"<i>Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>"
            )
            
            for user_chat_id in authorized_users:
                send_telegram_message(message, user_chat_id)
                time.sleep(0.5)  # Small delay between messages
        
        # Update state only if not an error
        if current_status != 'error':
            account_states[username] = current_status
        
        results.append({
            'username': username,
            'status': current_status,
            'checked_at': datetime.now().isoformat()
        })
        
        # Rate limiting between checks
        time.sleep(3)
    
    return results

def background_monitor():
    """Background thread for continuous monitoring"""
    print("🚀 Starting background monitoring...")
    time.sleep(10)  # Initial delay
    
    while True:
        try:
            if monitored_accounts:
                print(f"\n{'='*50}")
                print(f"🔄 Starting monitoring cycle at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                print(f"{'='*50}")
                results = monitor_accounts()
                print(f"✅ Monitoring complete. Checked {len(results)} accounts.")
                print(f"⏰ Next check in {CHECK_INTERVAL} seconds ({CHECK_INTERVAL//60} minutes)...")
            else:
                print(f"⏸️  No accounts to monitor. Waiting...")
        except Exception as e:
            print(f"❌ Error in monitoring cycle: {str(e)}")
            import traceback
            traceback.print_exc()
        
        time.sleep(CHECK_INTERVAL)

@app.route('/')
def home():
    """Health check endpoint"""
    return jsonify({
        'status': 'running',
        'bot_name': 'Instagram Monitor Bot',
        'monitoring_count': len(monitored_accounts),
        'accounts': monitored_accounts,
        'current_states': account_states,
        'check_interval_seconds': CHECK_INTERVAL,
        'check_interval_minutes': CHECK_INTERVAL // 60,
        'authorized_users_count': len(authorized_users),
        'timestamp': datetime.now().isoformat()
    })

@app.route('/webhook', methods=['POST', 'GET'])
def webhook():
    """Telegram webhook endpoint"""
    if request.method == 'GET':
        return jsonify({'status': 'Webhook endpoint is active', 'ok': True})
    
    try:
        update = request.json
        print(f"\n📨 Received update: {json.dumps(update, indent=2)}")
        
        if 'message' in update:
            message = update['message']
            chat_id = str(message['chat']['id'])
            text = message.get('text', '')
            username = message['from'].get('username', 'User')
            
            print(f"👤 Processing message from {username} ({chat_id}): {text}")
            handle_telegram_command(chat_id, text, username)
            print(f"✅ Command handled successfully")
        else:
            print(f"⚠️  No message in update: {update.keys()}")
        
        return jsonify({'ok': True})
    except Exception as e:
        print(f"❌ Webhook error: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)})

@app.route('/check')
def manual_check():
    """Manual trigger for account checking"""
    results = monitor_accounts()
    return jsonify({
        'success': True,
        'results': results,
        'timestamp': datetime.now().isoformat()
    })

@app.route('/status')
def status():
    """Get current status of all monitored accounts"""
    status_with_emojis = {
        acc: {
            'status': status,
            'emoji': get_status_emoji(status)
        }
        for acc, status in account_states.items()
    }
    
    return jsonify({
        'accounts': status_with_emojis,
        'monitored': monitored_accounts,
        'last_updated': datetime.now().isoformat()
    })

def setup_webhook():
    """Setup Telegram webhook"""
    if not TELEGRAM_BOT_TOKEN:
        print("❌ No bot token, skipping webhook setup")
        return
    
    # Get webhook URL from environment
    webhook_url = os.getenv('WEBHOOK_URL', '')
    
    if webhook_url:
        try:
            # Remove any trailing slashes
            webhook_url = webhook_url.rstrip('/')
            full_webhook = f"{webhook_url}/webhook"
            
            print(f"🔧 Setting webhook to: {full_webhook}")
            
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook"
            response = requests.post(url, json={'url': full_webhook}, timeout=10)
            
            print(f"📡 Response status: {response.status_code}")
            print(f"📄 Response body: {response.text}")
            
            if response.status_code == 200:
                result = response.json()
                if result.get('ok'):
                    print(f"✅ Webhook set successfully!")
                else:
                    print(f"❌ Webhook failed: {result.get('description')}")
            else:
                print(f"❌ Failed to set webhook: {response.text}")
                
            # Verify webhook
            time.sleep(1)
            verify_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getWebhookInfo"
            verify_response = requests.get(verify_url, timeout=10)
            print(f"📋 Webhook info: {verify_response.text}")
            
        except Exception as e:
            print(f"❌ Error setting webhook: {str(e)}")
            import traceback
            traceback.print_exc()
    else:
        print("⚠️  No WEBHOOK_URL set, webhook not configured")
        print("💡 Set WEBHOOK_URL environment variable to your Render app URL")

if __name__ == '__main__':
    print("\n" + "="*60)
    print("🤖 INSTAGRAM MONITOR BOT")
    print("="*60)
    
    # Load initial accounts
    load_accounts()
    
    # Setup webhook
    setup_webhook()
    
    # Start background monitoring thread
    monitor_thread = Thread(target=background_monitor, daemon=True)
    monitor_thread.start()
    
    print(f"\n✅ Bot started successfully!")
    print(f"📊 Monitoring {len(monitored_accounts)} accounts")
    print(f"⏰ Check interval: {CHECK_INTERVAL} seconds ({CHECK_INTERVAL//60} minutes)")
    print("="*60 + "\n")
    
    # Start Flask app
    port = int(os.getenv('PORT', 5000))
    app.run(host='0.0.0.0', port=port)


# ============================================================================
# requirements.txt
# ============================================================================
"""
flask==2.3.3
requests==2.31.0
gunicorn==21.2.0
"""


# ============================================================================
# render.yaml - Render Configuration
# ============================================================================
"""
services:
  - type: web
    name: instagram-monitor
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn app:app
    envVars:
      - key: TELEGRAM_BOT_TOKEN
        sync: false
      - key: TELEGRAM_CHAT_ID
        sync: false
      - key: CHECK_INTERVAL
        value: 600
      - key: WEBHOOK_URL
        sync: false
      - key: INSTAGRAM_ACCOUNTS
        value: ""
"""


# ============================================================================
# .env.example - Template for local development
# ============================================================================
"""
# Copy this file to .env and fill in your values

# Get this from @BotFather on Telegram
TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz

# Your Telegram chat ID (send /start to @userinfobot to get it)
TELEGRAM_CHAT_ID=123456789

# How often to check accounts (in seconds)
# 600 = 10 minutes, 1800 = 30 minutes, 3600 = 1 hour
CHECK_INTERVAL=600

# Your Render app URL (set this after deploying)
WEBHOOK_URL=https://your-app-name.onrender.com

# Optional: Pre-load accounts (comma-separated, no spaces)
INSTAGRAM_ACCOUNTS=username1,username2,username3

# Port (Render sets this automatically)
PORT=5000
"""


# ============================================================================
# .gitignore
# ============================================================================
"""
# Environment variables
.env

# Python
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
venv/
env/
ENV/

# Flask
instance/
.pytest_cache/

# IDE
.vscode/
.idea/
*.swp
*.swo

# OS
.DS_Store
Thumbs.db
"""


# ============================================================================
# README.md - Setup Instructions
# ============================================================================
"""
# Instagram Account Monitor Bot 🤖

Monitor Instagram accounts and get Telegram notifications when their status changes!

## Features ✨

- 🔍 **Real-time Monitoring** - Continuously checks Instagram accounts
- 📱 **Telegram Integration** - Get instant notifications via Telegram
- 🎯 **Multiple Status Detection**:
  - ✅ Active accounts
  - 🔒 Private accounts (still active)
  - ❌ Disabled/deactivated accounts
  - 🚫 Non-existent accounts
  - ⚠️ Error states
- 🔄 **Automatic Checking** - Configurable check intervals
- 👥 **Multi-user Support** - Multiple users can monitor accounts

## Setup Instructions 🚀

### 1. Create Telegram Bot

1. Open Telegram and search for `@BotFather`
2. Send `/newbot` and follow the instructions
3. Copy the **bot token** (looks like: `123456789:ABCdefGHIjklMNOpqrsTUVwxyz`)
4. Get your **Chat ID**:
   - Send a message to `@userinfobot`
   - Copy your chat ID number

### 2. Deploy to Render

1. Fork this repository
2. Go to [Render.com](https://render.com) and sign up
3. Click **New** → **Web Service**
4. Connect your GitHub repository
5. Configure:
   - **Name**: `instagram-monitor` (or your choice)
   - **Environment**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:app`

6. Add Environment Variables:
   ```
   TELEGRAM_BOT_TOKEN=your_bot_token_here
   TELEGRAM_CHAT_ID=your_chat_id_here
   CHECK_INTERVAL=600
   WEBHOOK_URL=https://your-app-name.onrender.com
   ```

7. Click **Create Web Service**

### 3. Set Webhook URL

After deployment:
1. Copy your Render app URL (e.g., `https://instagram-monitor-abc123.onrender.com`)
2. Update the `WEBHOOK_URL` environment variable with this URL
3. The webhook will be set automatically on restart

## Usage 📱

### Bot Commands

Send these commands to your bot on Telegram:

- `/start` - Show welcome message and help
- `/add username` - Add an account to monitor
- `/remove username` - Remove an account
- `/list` - Show all monitored accounts
- `/check` - Manually check all accounts
- `/status` - Show current status
- `/help` - Show help message

### Quick Add

Just send a username directly (without `/add`):
```
cristiano
```

The bot will automatically add and check the account!

### Status Types

- ✅ **Active** - Account is public and active
- 🔒 **Private** - Account is private but active
- ❌ **Disabled** - Account has been deactivated
- 🚫 **Not Found** - Account doesn't exist
- ⚠️ **Error** - Could not check (network issue)
- ❓ **Unknown** - Status unclear

## API Endpoints 🌐

Access these in your browser:

- `https://your-app.onrender.com/` - Health check
- `https://your-app.onrender.com/status` - Current status
- `https://your-app.onrender.com/check` - Manual check trigger

## Configuration ⚙️

### Check Interval

Set how often to check accounts (in seconds):
- 600 = 10 minutes (default)
- 1800 = 30 minutes
- 3600 = 1 hour

Update `CHECK_INTERVAL` environment variable.

### Pre-load Accounts

Add accounts on startup:
```
INSTAGRAM_ACCOUNTS=cristiano,leomessi,selenagomez
```

## Troubleshooting 🔧

### Bot not responding?
1. Check if the webhook is set correctly
2. Visit `/webhook` endpoint to verify it's active
3. Check Render logs for errors

### Accounts showing wrong status?
- Instagram may be rate-limiting requests
- Increase `CHECK_INTERVAL` to reduce frequency
- Add delays between checks (already implemented)

### Getting "error" status?
- Network issue or Instagram blocking requests
- Try checking from different IP
- Status will retry on next cycle

## Local Development 💻

1. Clone the repository:
   ```bash
   git clone <your-repo>
   cd instagram-monitor
   ```

2. Create `.env` file:
   ```bash
   cp .env.example .env
   ```

3. Edit `.env` with your values

4. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

5. Run the app:
   ```bash
   python app.py
   ```

## Important Notes ⚠️

- Instagram may rate-limit requests - use reasonable check intervals
- Private accounts are detected as "private" not "disabled"
- The bot uses public Instagram data only
- Requires stable internet connection
- Free Render tier may have cold starts (delays after inactivity)

## Support 💬

For issues or questions:
1. Check the logs in Render dashboard
2. Verify all environment variables are set
3. Test with known accounts (active and disabled)

## License 📄

MIT License - feel free to modify and use!
"""
