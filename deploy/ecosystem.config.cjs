const path = require("path");
const rootDir = path.resolve(__dirname, "..");

module.exports = {
  apps: [
    {
      name: "myprivatebot-core",
      cwd: rootDir,
      script: ".venv/bin/python",
      args: "-m core.main",
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
      env: {
        PYTHONPATH: rootDir,
        PYTHONUNBUFFERED: "1",
        MPB_MANAGED_ADAPTERS: "0",
      },
    },
    {
      name: "myprivatebot-discord",
      cwd: rootDir,
      script: ".venv/bin/python",
      args: "adapters/discord_bot/bot.py",
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        PYTHONPATH: rootDir,
        PYTHONUNBUFFERED: "1",
      },
    },
    {
      name: "myprivatebot-telegram",
      cwd: rootDir,
      script: ".venv/bin/python",
      args: "adapters/telegram_bot/bot.py",
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        PYTHONPATH: rootDir,
        PYTHONUNBUFFERED: "1",
      },
    },
  ],
};
