# Private StarAtlas workshop opt-in

- Scope: original developer deployment only; no update checks enabled.
- In the desktop hub information tab, choose workshop access: off (default), public, share.
- Off blocks external workshop requests. Public allows public list/detail GET and loads
  downloaded route locally from the validated detail body; no download-counter POST,
  quota/mine, install ID, authentication or local route/state payload. IP, user agent
  and user-entered search terms still reach the public server.
- Share requires deliberate in-app warning acceptance. Existing explicit user publish
  and management controls can then send installation ID and route/author data. No agent
  publishing. Turn off/public to remove permission for subsequent requests; an already
  authorized network request may remain in flight.
- Local mode lives in state/workshop_access.json. Refresh web map after change. Explicit
  environment AP_DISABLE_WORKSHOP=1 remains a kill switch. Normal launchers no longer
  unconditionally set it; they still disable automatic updates.
- Exact official origin https://xingtu.lucidmaple.cc, inferred from the verified v1.2.0
  release's serialized UPDATE_CHECK_URL constant and the pinned open-source
  workshop_client.service_url() origin derivation. WORKSHOP_API_URL is blank and the
  executable contains no workshop runtime hook. No protected code extracted/copied.
- Public list GET returned HTTP 200, 34 total at check; no login or credentials.
  Source: https://github.com/hikari1995/AzurPromilia-StarAtlas/releases/tag/v1.2.0
  and https://github.com/hikari1995/AzurPromilia-StarAtlas/blob/08e5f5e3654d64588c72a1bc51093aa15a8e8767/ap_map_overlay/workshop_client.py
- Network permission does not imply developer endorsement, game account protection, or
  any guarantee of continued third-party service availability.
