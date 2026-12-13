#!/usr/bin/env node
// Ponytail mode persistence for Antigravity.
// Mirrors the official SessionStart / UserPromptSubmit lifecycle semantics:
// - SessionStart injects the ruleset for the persisted level
// - PreInvocation detects an explicit mode command and updates the persisted level
// It only injects on session start or an explicit mode change, so ordinary turns
// do not pay an extra token cost.

const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { getDefaultMode, normalizeMode, isDeactivationCommand } = require('./ponytail-config');
const { getPonytailInstructions } = require('./ponytail-instructions');

const PLUGIN_DATA = process.env.PLUGIN_DATA ||
  path.join(os.homedir(), '.gemini', 'config', 'plugin-data', 'ponytail');
const STATE_PATH = path.join(PLUGIN_DATA, 'ponytail-state.json');
const MODE_RE = /^[/@$]?ponytail(?::ponytail)?\s*(?:(default)\s+)?(lite|full|ultra|off)?\s*$/i;

function readState() {
  try {
    const data = JSON.parse(fs.readFileSync(STATE_PATH, 'utf8').replace(/^\uFEFF/, ''));
    return normalizeMode(data.mode) || null;
  } catch (e) {
    return null;
  }
}

function writeState(mode) {
  fs.mkdirSync(PLUGIN_DATA, { recursive: true });
  const tmp = `${STATE_PATH}.${process.pid}.${crypto.randomBytes(6).toString('hex')}.tmp`;
  try {
    fs.writeFileSync(tmp, JSON.stringify({ mode, updatedAt: new Date().toISOString() }, null, 2));
    fs.renameSync(tmp, STATE_PATH);
  } catch (err) {
    try {
      fs.unlinkSync(tmp);
    } catch (cleanupErr) {
      if (cleanupErr && cleanupErr.code !== 'ENOENT') {
        process.stderr.write(`[ponytail] cleanup tmp failed: ${cleanupErr.message}\n`);
      }
    }
    throw err;
  }
}

function currentMode() {
  return (
    normalizeMode(process.env.PONYTAIL_MODE) ||
    readState() ||
    normalizeMode(getDefaultMode()) ||
    'full'
  );
}

function offText() {
  return 'PONYTAIL MODE ACTIVE — level: off\n\nPonytail is OFF for this conversation. Do not apply Ponytail minimal-code rules. All priority rules, validation, security, accessibility and execution-gate still apply.';
}

function modeText(mode, changed) {
  if (mode === 'off') return offText();
  const body = getPonytailInstructions(mode);
  const prefix = changed
    ? 'PONYTAIL MODE CHANGED — this block supersedes earlier Ponytail mode blocks.\n\n'
    : 'PONYTAIL MODE ACTIVE — this block supersedes any earlier Ponytail mode block.\n\n';
  return prefix + body;
}

function parseCommand(text) {
  const raw = String(text || '').trim();
  if (isDeactivationCommand(raw)) return { mode: 'off', changed: true };
  const match = raw.match(MODE_RE);
  if (!match) return null;
  if (!match[2]) return { report: true };
  return { mode: match[2].toLowerCase(), changed: true, explicitDefault: Boolean(match[1]) };
}

function emit(text) {
  if (!text) return;
  process.stdout.write(JSON.stringify({
    injectSteps: [{ systemMessage: { systemMessage: text } }],
  }));
}

let input = '';
let done = false;

function finish() {
  if (done) return;
  done = true;
  let data = {};
  try {
    data = input.trim() ? JSON.parse(input.replace(/^\uFEFF/, '')) : {};
  } catch (e) {
    data = {};
  }

  try {
    const event = String(data.hookEventName || '');
    const command = parseCommand(data.lastUserInput || data.prompt || '');

    if (command && command.report) {
      emit('PONYTAIL MODE = ' + currentMode());
      return;
    }

    if (command && command.mode) {
      writeState(command.mode);
      emit(modeText(command.mode, true));
      return;
    }

    if (event === 'SessionStart') {
      emit(modeText(currentMode(), false));
      return;
    }

    // Ordinary PreInvocation: no extra rule injection.
    process.stdout.write('{}');
  } catch (e) {
    // Fail open: a broken hook must never block a turn.
    process.stdout.write('{}');
  }
}

process.stdin.setEncoding('utf8');
process.stdin.on('data', (chunk) => { input += chunk; });
process.stdin.on('end', finish);
process.stdin.on('error', finish);
setTimeout(finish, 700).unref();
