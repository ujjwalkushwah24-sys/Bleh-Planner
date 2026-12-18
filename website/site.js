async function loadReleaseManifest() {
  const response = await fetch('release-manifest.json', { cache: 'no-store' });
  if (!response.ok) throw new Error('manifest unavailable');
  return response.json();
}

async function updateReleaseUi() {
  try {
    const release = await loadReleaseManifest();
    const notice = document.getElementById('release-notice');
    const download = document.getElementById('download');
    if (notice && download && release.published && release.apk_url && release.version) {
      download.href = release.apk_url;
      download.textContent = `Download v${release.version}`;
      notice.innerHTML = `<strong>Latest release: v${release.version}</strong> · SHA-256 is published beside the APK on GitHub Releases.`;
    }
    const releaseText = document.getElementById('release');
    const releaseLink = document.getElementById('release-link');
    if (releaseText && releaseLink && release.published) {
      releaseText.textContent = `Version ${release.version} is available. Verify ${release.sha256} before installation.`;
      releaseLink.href = release.release_url;
    }
    const releaseState = document.getElementById('release-state');
    if (releaseState && release.published) {
      releaseState.textContent = `Version ${release.version} is registered. Verify its checksum and signature before distribution.`;
    }
  } catch (_) {
    // Static fallback copy remains visible when the manifest is unavailable.
  }
}

updateReleaseUi();
