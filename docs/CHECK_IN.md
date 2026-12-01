# Check-in: camera (face) or fingerprint

Employees check in from **Home → Check in**. Two ways are offered (set by `HRM_CHECKIN_METHODS`):

| | Camera (face) | Fingerprint |
|---|---|---|
| What the employee does | Looks at the camera, then turns their head slightly when asked | Touches the fingerprint sensor of their phone or laptop |
| Who checks it | The server compares the face with the employee's approved face photos | The device checks the fingerprint, then signs a one-time code from the server with a key only that device has |
| What is stored | Time, location, the match score and the check-in photo | Time, location and the device name |
| One-time set-up | 3 photos with the camera, approved by HR | "Set up fingerprint on this device" (once per phone/laptop) |

## Location

The location is read **once, at the moment of check-in**: latitude, longitude and accuracy from the browser. Nothing is tracked afterwards.
If the device cannot give a location (location turned off, a desktop without it, permission refused), the employee must **type where they are working from** (for example "Home – Salt Lake, Kolkata"). This is how work-from-home check-ins are recorded. `HRM_CHECKIN_REQUIRE_LOCATION=false` makes the location optional.

HR sees, per day: method, face match score or device, the location (map link and accuracy, or the typed place) and the check-in photo.

## Face check-in

* **Set-up**: the employee takes 3 photos. Each must show exactly one face, and all three must be the same person. HR reviews the photos in **Attendance → Check-in setup** and approves or rejects them with a reason (`HRM_FACE_ENROLL_APPROVAL=false` skips the approval).
* **Check-in**: one photo looking straight at the camera, then one with the head turned slightly. Both must match the approved face (`HRM_FACE_MATCH_THRESHOLD`, default 0.40 cosine similarity), and the head turn must really change the angle of the face, so a still photo held up to the camera is refused (`HRM_FACE_LIVENESS`).
* **Engine**: OpenCV's YuNet face detector and SFace recogniser, running on the server. The two model files (~39 MB) are downloaded once with `python -m hr_management download-face-models` (checked against fixed SHA-256 hashes); the Docker image includes them. In development they are downloaded on first use.
* **Limits**: this is a practical office check, not bank-grade anti-spoofing. A video of the person on another screen could still pass. The saved check-in photo lets HR review anything unusual.

## Fingerprint check-in

* Web browsers cannot read fingerprints. The portal uses **WebAuthn** (passkeys), the standard way websites use a device's fingerprint sensor: Android and iPhone fingerprint, Windows Hello, Touch ID.
* The fingerprint never leaves the device. The device only says "the enrolled person verified" by signing a one-time challenge from the server. `userVerification = required`, so the device must verify the person. Most devices accept their own fallback too (face unlock or device PIN); a website cannot force "fingerprint only".
* An employee can register several devices and remove them; HR can remove any device in **Check-in setup**.
* The fingerprint enrolled on a device belongs to whoever set up that device, so a shared phone lets the other person check in. The location and the device name on every check-in help HR spot this.
* Separate fingerprint machines on the wall (for example ZKTeco) are not part of this. They usually have their own software that can send punches to the portal through an integration, but they cannot give a location.

## Requirements

* **HTTPS**. Camera, location and fingerprint only work on `https://` sites (and on `http://localhost` for development). On AWS the load balancer provides HTTPS.
* For local fingerprint testing open **http://localhost:8000**, not `http://127.0.0.1:8000`, because WebAuthn does not accept IP addresses.
* `HRM_WEBAUTHN_RP_ID` is the site's domain (for example `hr.kairoz.com`). Leave it empty to use the domain of `HRM_PUBLIC_BASE_URL`. Changing the domain later means employees register their devices again.

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `HRM_CHECKIN_METHODS` | `face,biometric` | Ways offered. Add `button` to keep the old one-click check-in during roll-out |
| `HRM_CHECKIN_REQUIRE_LOCATION` | `true` | GPS, or a typed place when GPS is not available |
| `HRM_FACE_MATCH_THRESHOLD` | `0.40` | Higher = stricter face match (the model's published value is 0.363) |
| `HRM_FACE_LIVENESS` | `true` | Ask for a small head turn |
| `HRM_FACE_ENROLL_APPROVAL` | `true` | HR approves new face set-ups |
| `HRM_FACE_MODEL_DIR` | `data/models` | Where the face models are kept (`/opt/hrm/models` in Docker) |
| `HRM_FACE_AUTO_DOWNLOAD` | on in development | Download the models on first use |
| `HRM_WEBAUTHN_RP_ID` | – | Domain for fingerprint check-in |

## Privacy

Face photos and face templates (128 numbers per photo) are biometric data. They are stored in the private file storage (S3 on AWS) and the database, are only visible to HR, and are deleted when HR resets the face set-up. Fingerprints are never received or stored. Tell employees what is collected and why, in line with your privacy policy (India's DPDP Act requires notice and consent).
