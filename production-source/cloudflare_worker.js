// Cloudflare Worker: scheduled every 5 minutes.
// Required Worker secrets: YOUTUBE_API_KEY, GITHUB_TOKEN
// Required KV binding: KENN_LIVE_STATE
const OWNER = "yanlynn982002-bot";
const REPO = "kenn-auto-clip-bot";
const WORKFLOW = "kenn-production.yml";
const BRANCH = "main";
const CHANNEL_ID = "UCww7AvmFMDVL1sDM4dcsHbQ";

async function getLiveVideo(env) {
  const rssUrl = `https://www.youtube.com/feeds/videos.xml?channel_id=${CHANNEL_ID}`;
  const rss = await fetch(rssUrl, { headers: { "User-Agent": "Mozilla/5.0" } });
  if (!rss.ok) throw new Error(`YouTube RSS HTTP ${rss.status}`);
  const xml = await rss.text();
  const ids = [...xml.matchAll(/<yt:videoId>([^<]+)<\/yt:videoId>/g)].map(m => m[1]).slice(0, 15);
  if (!ids.length) return null;
  const url = new URL("https://www.googleapis.com/youtube/v3/videos");
  url.search = new URLSearchParams({ part: "snippet,liveStreamingDetails", id: ids.join(","), key: env.YOUTUBE_API_KEY });
  const response = await fetch(url);
  if (!response.ok) throw new Error(`YouTube API HTTP ${response.status}`);
  const data = await response.json();
  for (const item of data.items || []) {
    const s = item.snippet || {};
    const l = item.liveStreamingDetails || {};
    if (s.channelId === CHANNEL_ID && (s.liveBroadcastContent === "live" || (l.actualStartTime && !l.actualEndTime))) {
      return { videoId: item.id, title: s.title || "Kenn Live", url: `https://www.youtube.com/watch?v=${item.id}` };
    }
  }
  return null;
}

async function hasActiveRun(env) {
  const url = `https://api.github.com/repos/${OWNER}/${REPO}/actions/runs?per_page=30`;
  const r = await fetch(url, { headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" } });
  if (!r.ok) throw new Error(`GitHub Actions list HTTP ${r.status}: ${await r.text()}`);
  const data = await r.json();
  return (data.workflow_runs || []).some(run => run.name === "KENN AUTO CLIP Production" && ["queued", "in_progress", "waiting", "requested"].includes(run.status));
}

async function dispatch(env, live) {
  const url = `https://api.github.com/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`;
  const r = await fetch(url, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json" },
    body: JSON.stringify({ ref: BRANCH, inputs: {} })
  });
  if (!r.ok) throw new Error(`GitHub dispatch HTTP ${r.status}: ${await r.text()}`);
  await env.KENN_LIVE_STATE.put("last-dispatched-video", live.videoId, { expirationTtl: 21600 });
}

async function check(env) {
  const live = await getLiveVideo(env);
  if (!live) {
    await env.KENN_LIVE_STATE.delete("last-live-video");
    return { success: true, live: false };
  }
  await env.KENN_LIVE_STATE.put("last-live-video", JSON.stringify(live), { expirationTtl: 86400 });
  if (await hasActiveRun(env)) return { success: true, live: true, dispatched: false, reason: "workflow already active", ...live };
  await dispatch(env, live);
  return { success: true, live: true, dispatched: true, ...live };
}

export default {
  async fetch(request, env) {
    try {
      const result = await check(env);
      return Response.json(result);
    } catch (e) {
      return Response.json({ success: false, error: String(e) }, { status: 500 });
    }
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(check(env));
  }
};
