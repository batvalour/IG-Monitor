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
    """Check if an Instagram account is active"""
    try:
        url = f"https://www.instagram.com/{username}/"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 404:
            return 'not_found'
        
        text = response.text.lower()
        
        if 'sorry, this page isn\'t available' in text or 'page not found' in text:
            return 'disabled'
        
        if response.status_code == 200:
            return 'active'
            
        return 'unknown'
        
    except requests.exceptions.RequestException as e:
        print(f"Error checking {username}: {str(e)}")
        return 'error'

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
            "<b>Available Commands:</b>\n"
            "/add username - Add account to monitor\n"
            "/remove username - Remove account\n"
            "/list - Show all monitored accounts\n"
            "/check - Check all accounts now\n"
            "/status - Show current status\n"
            "/help - Show this message\n\n"
            "Just send a username to add it!"
        )
        send_telegram_message(message, chat_id)
        
    elif text.startswith('/add '):
        account = text[5:].strip().replace('@', '')
        if account and account not in monitored_accounts:
            monitored_accounts.append(account)
            save_accounts()
            send_telegram_message(f"✅ Added @{account} to monitoring list!", chat_id)
        elif account in monitored_accounts:
            send_telegram_message(f"⚠️ @{account} is already being monitored!", chat_id)
        else:
            send_telegram_message("❌ Please provide a valid username!", chat_id)
            
    elif text.startswith('/remove '):
        account = text[8:].strip().replace('@', '')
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
            accounts_list = '\n'.join([f"• @{acc} - {account_states.get(acc, 'not checked yet')}" 
                                      for acc in monitored_accounts])
            message = f"📋 <b>Monitored Accounts ({len(monitored_accounts)}):</b>\n\n{accounts_list}"
        else:
            message = "📋 No accounts being monitored yet!\n\nUse /add username to start monitoring."
        send_telegram_message(message, chat_id)
        
    elif text == '/check':
        send_telegram_message("🔍 Checking all accounts... This may take a moment.", chat_id)
        results = monitor_accounts()
        
        status_summary = '\n'.join([f"• @{r['username']}: {r['status']}" for r in results])
        message = f"✅ <b>Check Complete!</b>\n\n{status_summary}"
        send_telegram_message(message, chat_id)
        
    elif text == '/status':
        if account_states:
            status_list = '\n'.join([f"• @{acc}: {status}" for acc, status in account_states.items()])
            message = f"📊 <b>Current Status:</b>\n\n{status_list}"
        else:
            message = "📊 No status data yet. Use /check to check accounts."
        send_telegram_message(message, chat_id)
        
    elif text == '/help':
        handle_telegram_command(chat_id, '/start', username)
        
    else:
        # If it's not a command, treat it as a username to add
        if not text.startswith('/'):
            account = text.replace('@', '').strip()
            if account and account not in monitored_accounts:
                monitored_accounts.append(account)
                save_accounts()
                send_telegram_message(f"✅ Added @{account} to monitoring list!", chat_id)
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
            
        username = username.strip()
        print(f"Checking {username}...")
        
        current_status = check_instagram_account(username)
        previous_status = account_states.get(username)
        
        # Notify ALL authorized users on status change
        if previous_status and previous_status != current_status and current_status != 'error':
            emoji = '✅' if current_status == 'active' else '❌'
            message = (
                f"🔔 <b>Instagram Status Change Alert</b>\n\n"
                f"Username: @{username}\n"
                f"Previous Status: {previous_status}\n"
                f"Current Status: {emoji} {current_status.upper()}\n"
                f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            
            for user_chat_id in authorized_users:
                send_telegram_message(message, user_chat_id)
        
        account_states[username] = current_status
        results.append({
            'username': username,
            'status': current_status,
            'checked_at': datetime.now().isoformat()
        })
        
        time.sleep(2)
    
    return results

def background_monitor():
    """Background thread for continuous monitoring"""
    print("Starting background monitoring...")
    time.sleep(10)
    
    while True:
        try:
            if monitored_accounts:
                print(f"\n--- Starting monitoring cycle at {datetime.now()} ---")
                results = monitor_accounts()
                print(f"Monitoring complete. Checked {len(results)} accounts.")
            print(f"Waiting {CHECK_INTERVAL} seconds until next check...\n")
        except Exception as e:
            print(f"Error in monitoring cycle: {str(e)}")
        
        time.sleep(CHECK_INTERVAL)

@app.route('/')
def home():
    """Health check endpoint"""
    return jsonify({
        'status': 'running',
        'monitoring': len(monitored_accounts),
        'accounts': monitored_accounts,
        'current_states': account_states,
        'check_interval': CHECK_INTERVAL,
        'authorized_users_count': len(authorized_users)
    })

@app.route('/webhook', methods=['POST', 'GET'])
def webhook():
    """Telegram webhook endpoint"""
    if request.method == 'GET':
        return jsonify({'status': 'Webhook endpoint is active', 'ok': True})
    
    try:
        update = request.json
        print(f"Received update: {json.dumps(update, indent=2)}")
        
        if 'message' in update:
            message = update['message']
            chat_id = str(message['chat']['id'])
            text = message.get('text', '')
            username = message['from'].get('username', 'User')
            
            print(f"Processing message from {username} ({chat_id}): {text}")
            handle_telegram_command(chat_id, text, username)
            print(f"Command handled successfully")
        else:
            print(f"No message in update: {update.keys()}")
        
        return jsonify({'ok': True})
    except Exception as e:
        print(f"Webhook error: {str(e)}")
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
    return jsonify({
        'accounts': account_states,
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
            
            print(f"Response status: {response.status_code}")
            print(f"Response body: {response.text}")
            
            if response.status_code == 200:
                result = response.json()
                if result.get('ok'):
                    print(f"✅ Webhook set successfully!")
                else:
                    print(f"❌ Webhook failed: {result.get('description')}")
            else:
                print(f"❌ Failed to set webhook: {response.text}")
                
            # Verify webhook
            verify_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getWebhookInfo"
            verify_response = requests.get(verify_url, timeout=10)
            print(f"📋 Webhook info: {verify_response.text}")
            
        except Exception as e:
            print(f"❌ Error setting webhook: {str(e)}")
            import traceback
            traceback.print_exc()
    else:
        print("⚠️ No WEBHOOK_URL set, webhook not configured")
        print("💡 Set WEBHOOK_URL environment variable to your Render app URL")

if __name__ == '__main__':
    # Load initial accounts
    load_accounts()
    
    # Setup webhook
    setup_webhook()
    
    # Start background monitoring thread
    monitor_thread = Thread(target=background_monitor, daemon=True)
    monitor_thread.start()
    
    # Start Flask app
    port = int(os.getenv('PORT', 5000))
    app.run(host='0.0.0.0', port=port)


# requirements.txt
"""
flask==2.3.3
requests==2.31.0
gunicorn==21.2.0
"""

# render.yaml - Render configuration
"""
services:
  - type: web
    name: instagram-monitor
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn app:app
    envVars:
      - key: TELEGRAM_BOT_TOKEN
        value: your_bot_token_here
      - key: TELEGRAM_CHAT_ID
        value: your_chat_id_here
      - key: CHECK_INTERVAL
        value: 600
      - key: WEBHOOK_URL
        value: https://your-app-name.onrender.com
"""

# .env.example - Create .env file for local testing
"""
TELEGRAM_BOT_TOKEN=123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
TELEGRAM_CHAT_ID=123456789
CHECK_INTERVAL=600
WEBHOOK_URL=https://your-app.onrender.com
PORT=5000
"""
