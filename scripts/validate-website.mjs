import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { pathToFileURL } from 'node:url';

const SECRET_PATTERNS = [
  /AIza[0-9A-Za-z_-]{20,}/,
  /(?:gsk_|sk-|ghp_)[0-9A-Za-z_-]{16,}/,
  /-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----/,
];

function httpsUrl(value, field) {
  if (typeof value !== 'string' || !value.startsWith('https://')) {
    throw new Error(`${field} must be an HTTPS URL`);
  }
  return value;
}

export function validateManifest(manifest) {
  if (!manifest || manifest.published !== true) {
    throw new Error('published release manifest is required before distribution');
  }
  if (!/^\d+\.\d+\.\d+$/.test(manifest.version)) {
    throw new Error('manifest version must use semantic version format');
  }
  httpsUrl(manifest.apk_url, 'apk_url');
  httpsUrl(manifest.release_url, 'release_url');
  httpsUrl(manifest.api_url, 'api_url');
  if (!/^[a-f0-9]{64}$/i.test(manifest.sha256)) {
    throw new Error('sha256 must be a 64-character hexadecimal digest');
  }
  if (typeof manifest.published_at !== 'string' || !manifest.published_at) {
    throw new Error('published_at is required');
  }
  return manifest;
}

export function validateWebsiteFiles(contents) {
  for (const content of contents) {
    if (/<script(?![^>]*\bsrc=)[^>]*>/i.test(content)) {
      throw new Error('inline script is blocked by the Cloudflare CSP');
    }
    for (const pattern of SECRET_PATTERNS) {
      if (pattern.test(content)) throw new Error('secret-like content found in public website files');
    }
  }
}

function cli() {
  const websiteDir = path.resolve(process.argv[2] || 'website');
  const manifestPath = path.join(websiteDir, 'release-manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  validateManifest(manifest);
  const files = fs.readdirSync(websiteDir, { withFileTypes: true })
    .filter((entry) => entry.isFile() && entry.name !== 'release-manifest.json')
    .map((entry) => fs.readFileSync(path.join(websiteDir, entry.name), 'utf8'));
  validateWebsiteFiles(files);
  console.log(`Website validation passed for release ${manifest.version}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) cli();
