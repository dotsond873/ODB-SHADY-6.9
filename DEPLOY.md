# Deploy ODB SHADY 6.9

This repository includes a Render Blueprint in `render.yaml`. It creates one small Python web service that serves the landing page and authenticated chat API from the same HTTPS origin.

## Model provider: Groq Cloud

ODB SHADY 6.9 is configured to use Groq Cloud through its OpenAI-compatible API.

- API base URL: `https://api.groq.com/openai/v1`
- Default model: `openai/gpt-oss-120b`
- Private API-key environment variable: `SHADY_API_KEY`

The model ID is configurable through `SHADY_MODEL`. Check Groq's current model catalog before changing it: https://console.groq.com/docs/models. Groq usage may incur charges or be subject to account rate limits; review the current pricing and limits before using it.

## Before deploying

You need:
- An active Groq Cloud API key.
- A private owner access token at least 32 characters long.

Generate a strong owner token on a trusted device:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Never paste either secret into GitHub files, chat messages, or source code.

## Deploy

1. Sign in to Render and choose **New → Blueprint**.
2. Select the public repository `dotsond873/ODB-SHADY-6.9`.
3. Review the service from `render.yaml`.
4. In the service's Environment settings, set the private values for `SHADY_ACCESS_TOKEN` and `SHADY_API_KEY`. Keep them secret. The Blueprint supplies the Groq endpoint and default model.
5. Deploy the service.
6. Open its HTTPS URL. Select **Enter ODB SHADY 6.9**, enter the owner token, and send a short test message.

Render hosting may also have plan limits or charges; review the current plan and any paid add-ons before confirming deployment.

### Keeping it free

The default setup needs no paid service: chat uses Groq's free tier by default, an optional `GEMINI_API_KEY` adds Gemini's free tier as the first provider, and the **Write code** mode runs scripts locally on the service host. Picture generation is the only metered path — leave `OPENAI_API_KEY` unset if you do not want it, and review each provider's current limits before relying on them.

### Code workspace

Set `SHADY_WORKSPACE` to choose where the Write code mode may read and write files (default `data/workspace`). On the free plan this directory is part of the ephemeral filesystem, so written files disappear on restart or redeploy, just like the SQLite database.

## Storage warning

The starter Blueprint uses a free web-service plan and does not attach a persistent disk. Its local SQLite memory database can be lost when the service restarts, redeploys, or is recycled. Treat this as a test deployment only until persistent storage and backups are configured. A persistent Render disk generally requires a paid service plan; do not enable one without reviewing and approving its cost.

## Security boundary

The chat API requires the owner bearer token. Use the HTTPS URL supplied by Render, do not share the owner token, and rotate it if it is exposed. The owner token is a single-owner gate, not a multi-user account system. The model can answer chat messages but does not receive unrestricted shell or server access.

## Health check

Render checks `/api/health`. The endpoint reports service health and whether a model provider was configured; it never returns credentials.

### Pictures and collaborator access

In the Render web service environment, set `OPENAI_API_KEY` to an OpenAI API key with image-model access and billing. Picture creation and edits use OpenAI's Images API with `gpt-image-2`. Text chat continues to use the existing Groq configuration. Photo edits send the selected photo and instructions to OpenAI. Picture results can be downloaded in the chat.

To give Beth her own access, set `SHADY_BETH_ACCESS_TOKEN` to a unique private code of at least 32 characters. Save and deploy. Both codes open the same chat and picture tools. Each tab starts a separate conversation.

### Image-editing timeout limitation

The Local Dream edit path is currently synchronous: the Render web request waits for the private host and streams SSE progress events back to the client. A 600-second read timeout is configured only for Local Dream edits; image generation remains at 180 seconds and connection establishment remains at 10 seconds. Render or an upstream proxy may impose a shorter request or idle timeout. If the platform terminates the request before the edit completes, synchronous editing cannot be made reliable solely by raising the read timeout; the next valid design is an asynchronous job queue with polling or push status. No asynchronous architecture or deployment change is included in this patch.
