import assert from 'node:assert/strict';
import test from 'node:test';
import { validateManifest, validateWebsiteFiles } from './validate-website.mjs';

test('rejects an unpublished manifest before distribution', () => {
  assert.throws(
    () => validateManifest({ published: false, version: '', apk_url: '', release_url: '', sha256: '', api_url: '' }),
    /published release manifest/i,
  );
});

test('accepts a complete HTTPS release manifest and safe site files', () => {
  const manifest = validateManifest({
    published: true,
    version: '1.4.0',
    apk_url: 'https://github.com/example/ai-planner/releases/download/v1.4.0/app-release.apk',
    release_url: 'https://github.com/example/ai-planner/releases/tag/v1.4.0',
    sha256: 'a'.repeat(64),
    api_url: 'https://api.example.com/',
    published_at: '2026-12-18T00:00:00Z',
  });
  assert.equal(manifest.version, '1.4.0');
  assert.doesNotThrow(() => validateWebsiteFiles([
    '<a href="https://github.com/example/ai-planner/releases/tag/v1.4.0">Release</a>',
    '<p>Provider keys remain server-side.</p>',
  ]));
});

test('accepts privacy wording about server-side credentials', () => {
  assert.doesNotThrow(() => validateWebsiteFiles([
    '<p>Firebase service-account credentials remain server-side.</p>',
  ]));
});

test('rejects credential-shaped content in public files', () => {
  assert.throws(
    () => validateWebsiteFiles(['const key = "AIzaSyDUMMYKEYVALUE123456789012345678901234";']),
    /secret-like/i,
  );
});

test('rejects inline scripts that the Cloudflare CSP would block', () => {
  assert.throws(
    () => validateWebsiteFiles(['<script>fetch("release-manifest.json")</script>']),
    /inline script/i,
  );
});
