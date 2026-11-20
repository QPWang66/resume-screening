# Resume Screener - Installation Guide

## For HR Users (Non-Technical)

This guide will help you install and run Resume Screener on your computer in about 10 minutes.

---

## Step 1: Install Docker Desktop (One-Time Setup)

Docker is a tool that runs our application. You only need to install it once.

### Windows:
1. Go to: https://www.docker.com/products/docker-desktop/
2. Click **"Download for Windows"**
3. Run the installer (double-click the downloaded file)
4. Follow the installation wizard (just click "Next" through it)
5. **Restart your computer** when prompted
6. After restart, Docker Desktop will start automatically (you'll see a whale icon in your taskbar)

### Mac:
1. Go to: https://www.docker.com/products/docker-desktop/
2. Click **"Download for Mac"** (choose Intel or Apple Chip based on your Mac)
3. Open the downloaded `.dmg` file
4. Drag Docker to your Applications folder
5. Open Docker from Applications
6. Click "Open" if you see a security warning

---

## Step 2: Start Resume Screener

### Windows:
1. Make sure Docker Desktop is running (whale icon in taskbar)
2. Double-click **`START.bat`**
3. Wait for the message "Resume Screener is now running!"
4. Your browser will open automatically to the app

### Mac/Linux:
1. Make sure Docker Desktop is running
2. Open Terminal in this folder
3. Run: `./start.sh`
4. Open your browser to: http://localhost:3000

---

## Step 3: Using the App

1. **Upload Resumes**: Drag & drop PDF resumes and paste the job description
2. **Review Criteria**: The AI will suggest screening criteria - adjust as needed
3. **Process**: Click "Start Screening" and wait for results
4. **Review Results**: See ranked candidates with scores and explanations
5. **Export**: Download results as CSV for your records

---

## Stopping the App

### Windows:
- Double-click **`STOP.bat`**

### Mac/Linux:
- Run: `./stop.sh`

Your data is saved automatically and will be there next time you start.

---

## LLM Setup (AI Brain)

Resume Screener needs an AI model to analyze resumes. You have two options:

### Option A: Use Ollama (Free, Local - Recommended for Privacy)

1. Download Ollama from: https://ollama.com/download
2. Install it (just click through the installer)
3. Open a terminal/command prompt and run:
   ```
   ollama pull llama3.2
   ```
4. Keep Ollama running when using Resume Screener

**Note**: The app is pre-configured to use Ollama. Just make sure Ollama is running!

### Option B: Use Anthropic Claude (Better Quality, Paid)

1. Get an API key from: https://console.anthropic.com/
2. Open the `.env` file in the app folder with Notepad
3. Change the settings to:
   ```
   ANTHROPIC_API_KEY=your-key-here
   LLM_PROVIDER=anthropic
   LLM_MODEL=claude-sonnet-5-5
   ```
4. Save the file and restart the app

**Or**: Just click the LLM status indicator in the app (top corner) to change settings anytime!

---

## Troubleshooting

### "Docker is not running"
- Make sure Docker Desktop is open (look for the whale icon)
- Wait a minute after starting Docker - it takes time to fully start

### "LLM OFFLINE" in the app
- If using Ollama: Make sure Ollama is running
- If using Anthropic: Check your API key in Settings (click the status indicator)

### App won't start
- Try running STOP.bat first, then START.bat again
- Restart Docker Desktop and try again

### First run is slow
- This is normal! Docker is downloading and building the app
- Subsequent starts will be much faster

---

## Need Help?

Contact your IT department or the person who set up this application for you.

---

*Resume Screener - Making hiring smarter, one resume at a time.*
