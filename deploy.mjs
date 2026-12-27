// One-time Railway deployment from a clean staging folder. No Telegram secrets in command arguments.
import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createInterface } from "node:readline/promises";
import { Writable } from "node:stream";
import { randomBytes } from "node:crypto";
const root = dirname(fileURLToPath(import.meta.url));
let dir = root,
  created = false;
function rail(args, secret, optional = false) {
  const opts = {
    cwd: dir,
    shell: process.platform === "win32",
    stdio: secret ? ["pipe", "ignore", "ignore"] : "inherit",
  };
  if (secret) opts.input = secret;
  const result = spawnSync(
    "npx",
    ["--yes", "@railway/cli@5.91.2", ...args],
    opts,
  );
  if (result.status !== 0 && !optional)
    throw Error(
      "Railway could not complete the " +
        args[0] +
        " step. Check your connection and account.",
    );
  return result.status === 0;
}
async function ask(title, hidden = false) {
  const silent = new Writable({
    write(chunk, encoding, next) {
      next();
    },
  });
  if (hidden) process.stdout.write(title);
  const rl = createInterface({
    input: process.stdin,
    output: hidden ? silent : process.stdout,
    terminal: true,
    historySize: 0,
  });
  try {
    return (await rl.question(hidden ? "" : title)).trim();
  } finally {
    rl.close();
    if (hidden) console.log();
  }
}
async function tg(token, method, args = {}) {
  try {
    const resp = await fetch(
      "https://api.telegram.org/bot" + token + "/" + method,
      {
        method: "POST",
        redirect: "error",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(args),
        signal: AbortSignal.timeout(21000),
      },
    );
    const data = await resp.json();
    if (data.ok) return data.result;
  } catch {}
  throw Error(
    "Telegram could not verify this new bot. Check its token and make sure it has no other worker or webhook.",
  );
}
async function pair(token, bot) {
  const nonce = randomBytes(16).toString("hex");
  console.log(
    "\nOpen this private link yourself, then tap Start. Do not forward it.\nhttps://t.me/" +
      bot +
      "?start=" +
      nonce,
  );
  const until = Date.now() + 150000;
  while (Date.now() < until) {
    const msgs = await tg(token, "getUpdates", {
      timeout: 8,
      allowed_updates: ["message"],
      limit: 100,
    });
    for (const { message: m } of msgs) {
      if (
        m?.chat.type === "private" &&
        m.chat.id === m.from.id &&
        m.text === "/start " + nonce
      ) {
        console.log("Telegram user ID matched  " + m.from.id);
        if ((await ask("Is that your ID? Type YES to continue  ")) === "YES")
          return String(m.from.id);
        throw Error("Pairing cancelled.");
      }
    }
    await new Promise((r) => setTimeout(r, 1200));
  }
  throw Error(
    "Pairing timed out. Try a fresh BotFather bot or enter the numeric Telegram ID directly.",
  );
}
const inputs = [
  "Dockerfile",
  ".dockerignore",
  "requirements.txt",
  "start.py",
  "appeal.py",
  "storage.py",
  "tracking.py",
  "documents.py",
  "bot.py",
  "railway.json",
  "browser/manifest.json",
  "browser/AppealDesk.user.js",
];
function stage() {
  const folder = mkdtempSync(join(tmpdir(), "appeal-desk-"));
  for (const s of inputs) {
    if (!existsSync(join(root, s)))
      throw Error("Extract all files before running the launcher.");
    cpSync(join(root, s), join(folder, s));
  }
  return folder;
}
async function main() {
  if (Number(process.versions.node.split(".")[0]) < 22)
    throw Error("Use Node.js 22 or later.");
  dir = stage();
  if (process.argv.includes("--check")) {
    console.log("Verified all deployment files locally.");
    return;
  }
  console.log(
    "Appeal Desk  /  First-time Railway deployment\nThis creates a new private Docker worker and a persistent /data volume.\nRailway may charge for compute and storage. Use an unused Telegram bot.\nYou will sign in to Railway and provide the bot token on this computer.",
  );
  if ((await ask("To continue, type DEPLOY  ")) !== "DEPLOY") return;
  if (!rail(["whoami"], undefined, true)) rail(["login"]);
  const token = await ask(
    "Paste a new BotFather token (hidden), then press Enter  ",
    true,
  );
  if (!/^\d{4,}:[\w-]{20,}$/.test(token)) throw Error("Invalid token format.");
  const user = await tg(token, "getMe");
  if (!user?.is_bot || !user.username)
    throw Error("Please verify the Telegram bot.");
  console.log("Bot  @" + user.username);
  const owners =
    (await ask(
      "Your numeric Telegram ID, or press Enter to pair using a private link  ",
    )) || (await pair(token, user.username));
  if (!/^\d{4,18}$/.test(owners))
    throw Error("Enter the numeric Telegram ID only.");
  const service = "appeal-desk";
  rail(["init", "--name", service]);
  created = true;
  rail(["add", "--service", service]);
  rail(["service", "link", service]);
  rail(["volume", "add", "--mount-path", "/data"]);
  for (const [k, v] of Object.entries({
    BOT_TOKEN: token,
    OWNER_IDS: owners,
  })) {
    rail(
      ["variable", "set", k, "--stdin", "--service", service, "--skip-deploys"],
      v,
    );
  }
  rail(["up", "--service", service, "--detach"]);
  console.log(
    "Deployment queued. Check Railway logs, then open https://t.me/" +
      user.username +
      " and send /start.",
  );
  console.log(
    "For automatic Creator/Business lookups, set IG_USER_ID and IG_ACCESS_TOKEN in Railway. See README.md.",
  );
}
try {
  await main();
} catch (e) {
  console.error(e.message);
  if (created)
    console.error(
      "The project may exist. Finish in the Railway dashboard instead of creating another project. The source folder is " +
        dir,
    );
  process.exitCode = 1;
} finally {
  if (dir !== root && !created) rmSync(dir, { recursive: true, force: true });
  else if (created)
    console.log("Local staged source directory linked to Railway  " + dir);
}
