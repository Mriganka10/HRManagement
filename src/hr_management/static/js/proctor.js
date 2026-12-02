/* Camera and microphone monitoring for the mock test and the interview (ported from Job-Hunting-Agent).
   Face and object detection run on this device (MediaPipe); no video or audio is uploaded.
   Only typed events ("multiple_faces", "tab_hidden", ...) and a heartbeat go to the server,
   which counts warnings and ends the assessment at the limit. */
(function () {
  'use strict';
  const ASSETS = Object.assign({
    vision: 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21/+esm',
    wasm: 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21/wasm',
    face: 'https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite',
    objects: 'https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite',
  }, window.HRM_PROCTOR_ASSETS || {});
  const NAMES = {
    tab_hidden: 'You switched away from the assessment tab.',
    fullscreen_exit: 'You left fullscreen mode.',
    camera_lost: 'The camera stopped.',
    microphone_lost: 'The microphone stopped.',
    face_absent: 'Your face was not visible for several seconds.',
    multiple_faces: 'More than one face was visible.',
    face_obscured: 'Your face is too far away or partly outside the camera view.',
    poor_lighting: 'Your face is hard to see. Improve the lighting.',
    device_visible: 'A phone or another screen was visible to the camera.',
  };

  class Proctor {
    constructor(video, { onStatus, onEnded } = {}) {
      this.video = video;
      this.onStatus = onStatus || (() => {});
      this.onEnded = onEnded || (() => {});
      this.stream = null;
      this.active = false;
      this.busy = false;
      this.counts = {};
      this.incidents = {};
      this.pending = new Set();
      this.lastObjectCheck = -Infinity;
      this.canvas = document.createElement('canvas');
      this.canvas.width = 64;
      this.canvas.height = 48;
      this.dialog = document.createElement('div');
      this.dialog.className = 'proctor-dialog';
      this.dialog.hidden = true;
      this.dialog.innerHTML = '<section role="alertdialog" aria-modal="true" aria-labelledby="proctor-title"><h2 id="proctor-title"></h2><p id="proctor-message"></p><button type="button" class="btn" id="proctor-continue">Continue</button></section>';
      document.body.appendChild(this.dialog);
      this.dialog.querySelector('button').addEventListener('click', async () => {
        if (this.ended) { this.dialog.hidden = true; this.onEnded(this.reason || ''); return; }
        if (!document.fullscreenElement) {
          try { await document.documentElement.requestFullscreen(); } catch (_) { this.onStatus('Re-enter fullscreen to continue.'); return; }
        }
        this.dialog.hidden = true;
      });
      this.visibilityHandler = () => { if (this.active && document.visibilityState === 'hidden') this.signal('tab_hidden'); };
      this.fullscreenHandler = () => { if (this.active && !document.fullscreenElement && document.visibilityState === 'visible') this.signal('fullscreen_exit'); };
      document.addEventListener('visibilitychange', this.visibilityHandler);
      document.addEventListener('fullscreenchange', this.fullscreenHandler);
    }

    async enable() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error('Camera and microphone need HTTPS (or localhost) and a supported browser.');
      this.closeMedia();
      this.lastObjectCheck = -Infinity;
      this.lastDevices = false;
      try {
        this.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 } }, audio: true });
      } catch (error) {
        throw new Error(error && error.name === 'NotAllowedError' ? 'Camera or microphone permission was blocked. Allow both in the browser and try again.' : 'No camera or microphone was found.');
      }
      if (!this.stream.getVideoTracks().some((t) => t.readyState === 'live') || !this.stream.getAudioTracks().some((t) => t.readyState === 'live')) {
        this.closeMedia();
        throw new Error('Both the camera and the microphone must be on.');
      }
      this.video.srcObject = this.stream;
      await this.video.play();
      this.onStatus('Camera and microphone connected. Checking your face and lighting…');
      try { await this.loadVision(); } catch (_) {
        throw new Error('The face check could not be loaded. Check your internet connection and try again.');
      }
      await this.checkRoom();
      for (const track of this.stream.getTracks()) {
        const kind = track.kind === 'video' ? 'camera_lost' : 'microphone_lost';
        track.addEventListener('ended', () => this.active && this.signal(kind));
        track.addEventListener('mute', () => this.active && this.signal(kind));
      }
      this.onStatus('Camera, microphone, face and lighting checks passed.');
    }

    async checkRoom() {
      const deadline = performance.now() + 6000;
      let good = 0;
      let last = { faces: 0, brightness: 0, faceArea: 0, devices: false };
      while (performance.now() < deadline) {
        if (!this.stream || !this.stream.getTracks().every((t) => t.readyState === 'live' && t.enabled)) throw new Error('The camera or microphone disconnected. Reconnect it and check again.');
        last = this.inspect();
        good = this.roomProblem(last) ? 0 : good + 1;
        if (good >= 2) return;
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
      throw new Error(`${this.roomProblem(last)} Adjust your setup, then check again.`);
    }

    roomProblem(check) {
      if (check.faces > 1) return 'More than one face is visible.';
      if (check.faces === 0) return 'No face detected. Face the camera.';
      if (check.faceArea < 0.025) return 'Your face is too far away or partly outside the camera view.';
      if (check.brightness < 35) return 'Your face is too dark. Add light in front of you.';
      if (check.devices) return 'A phone or another screen is visible. Remove it from view.';
      return '';
    }

    async loadVision() {
      if (this.faceDetector) return;
      const vision = await import(ASSETS.vision);
      const files = await vision.FilesetResolver.forVisionTasks(ASSETS.wasm);
      this.faceDetector = await vision.FaceDetector.createFromOptions(files, { baseOptions: { modelAssetPath: ASSETS.face }, runningMode: 'VIDEO', minDetectionConfidence: 0.55 });
      try {
        this.objectDetector = await vision.ObjectDetector.createFromOptions(files, { baseOptions: { modelAssetPath: ASSETS.objects }, runningMode: 'VIDEO', scoreThreshold: 0.55, maxResults: 8 });
      } catch (_) { this.objectDetector = null; /* the phone/screen check is skipped; face checks still run */ }
    }

    inspect() {
      const v = this.video;
      if (!v.videoWidth || !v.videoHeight) return { faces: 0, brightness: 0, faceArea: 0, devices: false };
      const faces = this.faceDetector.detectForVideo(v, performance.now()).detections || [];
      const box = faces[0] && faces[0].boundingBox;
      const ctx = this.canvas.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(v, 0, 0, 64, 48);
      const pixels = ctx.getImageData(0, 0, 64, 48).data;
      const x0 = box ? Math.max(0, Math.floor(box.originX * 64 / v.videoWidth)) : 0;
      const y0 = box ? Math.max(0, Math.floor(box.originY * 48 / v.videoHeight)) : 0;
      const x1 = box ? Math.min(64, Math.ceil((box.originX + box.width) * 64 / v.videoWidth)) : 64;
      const y1 = box ? Math.min(48, Math.ceil((box.originY + box.height) * 48 / v.videoHeight)) : 48;
      let light = 0; let samples = 0;
      for (let y = y0; y < y1; y += 1) for (let x = x0; x < x1; x += 1) { const i = (y * 64 + x) * 4; light += (pixels[i] + pixels[i + 1] + pixels[i + 2]) / 3; samples += 1; }
      let devices = this.lastDevices || false;
      if (this.objectDetector && performance.now() - this.lastObjectCheck > 2500) {
        this.lastObjectCheck = performance.now();
        const objects = this.objectDetector.detectForVideo(v, performance.now()).detections || [];
        devices = objects.some((o) => (o.categories || []).some((c) => ['cell phone', 'laptop', 'tablet', 'tv'].includes(String(c.categoryName || '').toLowerCase()) && c.score >= 0.55));
        this.lastDevices = devices;
      }
      return { faces: faces.length, brightness: samples ? light / samples : 0, faceArea: box ? (box.width * box.height) / (v.videoWidth * v.videoHeight) : 0, devices };
    }

    async enterFullscreen() {
      if (!this.stream || !this.stream.getTracks().every((t) => t.readyState === 'live' && t.enabled)) throw new Error('Turn on the camera and microphone first.');
      await document.documentElement.requestFullscreen();
      if (!document.fullscreenElement) throw new Error('Fullscreen is required.');
    }

    activate(applicationId, kind) {
      this.base = `/api/applications/${applicationId}/proctor`;
      this.kind = kind;
      this.active = true;
      this.ended = false;
      this.monitor = setInterval(() => this.sample(), 1200);
      this.beat = setInterval(() => this.heartbeat(), 10000);
      this.heartbeat();
    }

    sample() {
      if (!this.active || this.busy || document.visibilityState === 'hidden') return;
      if (!this.stream || !this.stream.getTracks().every((t) => t.readyState === 'live' && t.enabled)) { this.observe('camera_lost', true, 2); return; }
      this.busy = true;
      try {
        const f = this.inspect();
        this.observe('multiple_faces', f.faces > 1, 2);
        this.observe('face_absent', f.faces === 0, 4);
        this.observe('face_obscured', f.faces === 1 && f.faceArea < 0.025, 5);
        this.observe('poor_lighting', f.brightness < 35, 7);
        this.observe('device_visible', f.devices, 2);
      } catch (_) { this.onStatus('Video check interrupted; keep the camera available.'); } finally { this.busy = false; }
    }

    observe(name, present, threshold) {
      this.counts[name] = present ? (this.counts[name] || 0) + 1 : 0;
      if (!present) this.incidents[name] = false;
      if (this.counts[name] >= threshold && !this.incidents[name]) { this.incidents[name] = true; this.signal(name); }
    }

    async post(path, body) {
      const response = await fetch(`${this.base}/${path}`, { method: 'POST', credentials: 'same-origin', keepalive: true,
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' }, body: JSON.stringify(body) });
      return response.ok ? response.json() : null;
    }

    async signal(signal) {
      if (!this.active || this.pending.has(signal)) return;
      this.pending.add(signal);
      try {
        const id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
        const state = await this.post('event', { kind: this.kind, signal, event_id: id });
        if (state) this.apply(state, signal); else this.onStatus('Monitoring connection problem; reconnecting.');
      } catch (_) { this.onStatus('Monitoring connection problem; reconnecting.'); } finally { this.pending.delete(signal); }
    }

    async heartbeat() {
      if (!this.active) return;
      try { const state = await this.post('heartbeat', { kind: this.kind }); if (state) this.apply(state); } catch (_) { this.onStatus('Monitoring connection interrupted. Reconnect within one minute.'); }
    }

    apply(state, signal) {
      if (state.status === 'terminated') {
        this.ended = true;
        this.reason = state.reason || '';
        this.stop(false);
        this.show('Assessment stopped', `${state.reason || 'The assessment was stopped by camera monitoring.'} Your saved answers will be submitted.`, 'View my application');
      } else if (state.action === 'warning') {
        const limit = Number(state.limit || 3);
        this.show(`Warning ${state.warnings} of ${limit - 1}`, `${NAMES[signal] || 'A monitoring problem was detected.'} Warning ${limit} ends the assessment.`, 'Continue');
        this.onStatus(`Warning ${state.warnings}: ${NAMES[signal] || signal}`);
      }
    }

    show(title, message, button) {
      this.dialog.querySelector('#proctor-title').textContent = title;
      this.dialog.querySelector('#proctor-message').textContent = message;
      this.dialog.querySelector('button').textContent = button;
      this.dialog.hidden = false;
    }

    closeMedia() {
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
      if (this.video) this.video.srcObject = null;
    }

    stop(exitFullscreen = true) {
      this.active = false;
      clearInterval(this.monitor); clearInterval(this.beat);
      this.closeMedia();
      if (exitFullscreen && document.fullscreenElement) document.exitFullscreen().catch(() => {});
    }

    destroy() {
      this.stop();
      document.removeEventListener('visibilitychange', this.visibilityHandler);
      document.removeEventListener('fullscreenchange', this.fullscreenHandler);
      this.dialog.remove();
    }
  }

  window.HRM = window.HRM || {};
  window.HRM.Proctor = Proctor;
}());
