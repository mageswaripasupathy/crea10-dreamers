import { useState } from "react";
import {
  FileText,
  Video,
  Upload,
  ArrowRight,
  Globe,
  Sparkles,
  FileCheck,
  Download,
  ExternalLink,
  BarChart3,
  ShieldCheck
} from "lucide-react";
import jsPDF from "jspdf";
import autoTable from "jspdf-autotable";

// video-localization-agent-aws runs as a separate, long-running server (not
// Lambda - its renders can take well past API Gateway's 30s limit, and it
// depends on a static ffmpeg binary + a local Whisper model). For this
// prototype it's just left running on the workshop instance and reached
// over the public CloudFront route documented in CLAUDE.md, rather than
// folded into the Lambda-hosted Creator Intelligence API.
const VIDEO_AGENT_API_BASE = "https://d399be3j0b8dvl.cloudfront.net/app/8511";

// Mirrors brand_kit.LANGUAGE_LOCALES in both backends - the market each
// supported language is localized for, so the creator shortlist shown
// alongside a localized video is scoped to the one market that actually
// matches the language just picked, not every market from the brief.
const LANGUAGE_TO_MARKET = {
  English: { code: "GB", name: "United Kingdom" },
  Arabic: { code: "AE", name: "UAE" },
  Portuguese: { code: "BR", name: "Brazil" },
  Hindi: { code: "IN", name: "India" },
  Japanese: { code: "JP", name: "Japan" }
};

function FileSlot({ file, onFileSelect, accept, hint, accentText, accentHover, accentBg }) {
  return (
    <div>
      <label
        className={`border-2 border-dashed border-gray-300 hover:${accentHover} hover:bg-gray-50 rounded-xl p-6 flex flex-col items-center cursor-pointer transition`}
      >
        <Upload size={24} className={accentText} />
        <p className="font-medium text-sm mt-3">Click to upload or drag and drop</p>
        <p className="text-xs text-gray-400 mt-2">{hint}</p>
        <input
          type="file"
          accept={accept}
          className="hidden"
          onChange={(event) => onFileSelect(event.target.files?.[0] || null)}
        />
      </label>

      {file && (
        <div className={`mt-3 p-3 ${accentBg} rounded-lg flex items-center gap-3`}>
          <FileCheck size={18} className={`${accentText} shrink-0`} />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium truncate">{file.name}</p>
            <p className="text-xs text-gray-500">
              {(file.size / (1024 * 1024)).toFixed(2)} MB
            </p>
          </div>
          <button type="button" onClick={() => onFileSelect(null)} className="text-gray-500 text-sm">
            Remove
          </button>
        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  const [briefFile, setBriefFile] = useState(null);
  const [videoFile, setVideoFile] = useState(null);

  const [aspectRatio, setAspectRatio] = useState("9:16");
  const [targetDuration, setTargetDuration] = useState(15);
  const [dubAudio, setDubAudio] = useState(false);
  const [language, setLanguage] = useState("English");

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");

  const [campaignError, setCampaignError] = useState("");
  const [videoError, setVideoError] = useState("");

  const [analysisResult, setAnalysisResult] = useState(null);
  const [creatorResults, setCreatorResults] = useState([]);
  const [reserveResults, setReserveResults] = useState([]);
  const [summary, setSummary] = useState(null);
  const [marketPoolSizes, setMarketPoolSizes] = useState({});
  const [activeCreatorTab, setActiveCreatorTab] = useState("Shortlisted");
  const [showForecastDashboard, setShowForecastDashboard] = useState(false);
  const [showApproveConfirm, setShowApproveConfirm] = useState(false);
  const [isApproved, setIsApproved] = useState(false);
  const [isGeneratingPdf, setIsGeneratingPdf] = useState(false);

  const [videoResult, setVideoResult] = useState(null);

  const formatPercentage = (value) => {
    if (value === null || value === undefined || value === "") return "N/A";
    const number = Number(value);
    if (Number.isNaN(number)) return "N/A";
    return `${(number <= 1 ? number * 100 : number).toFixed(1)}%`;
  };

  const runCampaignAnalysis = async () => {
    const formData = new FormData();
    formData.append("file", briefFile);

    const response = await fetch("api/campaign/analyze", {
      method: "POST",
      body: formData
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Campaign analysis failed");
    }

    setAnalysisResult(data.campaign_requirements);
    setCreatorResults(data.creators || []);
    setReserveResults(data.reserves || []);
    setSummary(data.summary);
    setMarketPoolSizes(data.market_pool_sizes || {});
  };

  const runVideoLocalization = async () => {
    setStatusMessage("Uploading video and detecting scenes...");
    const uploadForm = new FormData();
    uploadForm.append("file", videoFile);
    const uploadRes = await fetch(`${VIDEO_AGENT_API_BASE}/api/videos`, {
      method: "POST",
      body: uploadForm
    });
    const uploadData = await uploadRes.json();
    if (!uploadRes.ok) {
      throw new Error(uploadData.detail || "Video upload failed");
    }
    const videoId = uploadData.video_id;

    setStatusMessage("Asking the Video Analysis Agent to pick scenes...");
    const variantRes = await fetch(`${VIDEO_AGENT_API_BASE}/api/videos/${videoId}/variants`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target_duration: targetDuration,
        aspect_ratio: aspectRatio,
        creative_prompt: ""
      })
    });
    const variant = await variantRes.json();
    if (!variantRes.ok) {
      throw new Error(variant.detail || "Scene selection failed");
    }

    setStatusMessage("Rendering the localized variant (this can take a minute)...");
    const renderRes = await fetch(`${VIDEO_AGENT_API_BASE}/api/videos/${videoId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        selected_scenes: variant.selected_scenes,
        aspect_ratio: aspectRatio,
        fit_mode: "crop",
        localize_language: language,
        dub_audio: dubAudio
      })
    });
    const renderData = await renderRes.json();
    if (!renderRes.ok) {
      throw new Error(renderData.detail || "Render failed to start");
    }
    const { render_id } = renderData;

    let result;
    while (true) {
      await new Promise((resolve) => setTimeout(resolve, 3000));
      const pollRes = await fetch(`${VIDEO_AGENT_API_BASE}/api/videos/${videoId}/renders/${render_id}`);
      result = await pollRes.json();
      if (!pollRes.ok) {
        throw new Error(result.detail || "Render status check failed");
      }
      if (result.status === "done" || result.status === "error") break;
    }
    if (result.status === "error") {
      throw new Error(result.error || "Render failed");
    }

    setVideoResult({
      downloadUrl: `${VIDEO_AGENT_API_BASE}/${result.download_url}`,
      videoSummary: variant.video_summary,
      creativeRationale: variant.creative_rationale
    });
  };

  const handleGenerateCampaign = async () => {
    if (!briefFile || !videoFile) return;

    setIsSubmitting(true);
    setCampaignError("");
    setVideoError("");
    setAnalysisResult(null);
    setVideoResult(null);
    setIsApproved(false);
    setStatusMessage("Analysing campaign brief and localizing video in parallel...");

    const [campaignOutcome, videoOutcome] = await Promise.allSettled([
      runCampaignAnalysis(),
      runVideoLocalization()
    ]);

    if (campaignOutcome.status === "rejected") {
      setCampaignError(campaignOutcome.reason?.message || "Campaign analysis failed");
    }
    if (videoOutcome.status === "rejected") {
      setVideoError(videoOutcome.reason?.message || "Video localization failed");
    }

    setStatusMessage("");
    setIsSubmitting(false);
  };

  // Mirrors kpi.py's build_dashboard_html COLORS - keeps the per-market
  // accent in the PDF consistent with the live KPI dashboard.
  const MARKET_COLORS = { GB: [37, 125, 224], BR: [244, 114, 48], AE: [0, 184, 148], IN: [242, 166, 0], JP: [238, 127, 172] };
  const INDIGO = [79, 70, 229];
  const SLATE = [31, 41, 55];

  const formatCompact = (n) => {
    const number = Number(n) || 0;
    const abs = Math.abs(number);
    if (abs >= 1e9) return `${(number / 1e9).toFixed(1)}B`;
    if (abs >= 1e6) return `${(number / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${(number / 1e3).toFixed(1)}K`;
    return number.toLocaleString();
  };

  // Captures the rendered video's very first frame as a JPEG data URL for
  // the PDF's cover thumbnail. The video-localization-agent-aws backend sends a wide-open
  // CORS header on every response (see app.py), so crossOrigin="anonymous"
  // here is enough to draw the frame to canvas without tainting it.
  const captureFirstFrame = (videoUrl) =>
    new Promise((resolve) => {
      const video = document.createElement("video");
      video.crossOrigin = "anonymous";
      video.muted = true;
      video.preload = "auto";
      video.src = videoUrl;

      const finish = (dataUrl) => resolve(dataUrl);
      video.addEventListener("loadeddata", () => {
        video.currentTime = 0.05;
      });
      video.addEventListener("seeked", () => {
        try {
          const canvas = document.createElement("canvas");
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
          finish(canvas.toDataURL("image/jpeg", 0.92));
        } catch {
          finish(null);
        }
      });
      video.addEventListener("error", () => finish(null));
      setTimeout(() => finish(null), 8000);
    });

  const fetchForecast = async (marketCode, rowIds) => {
    try {
      const response = await fetch(
        `api/kpi/forecast?markets=${marketCode}&row_ids=${rowIds.join(",")}`
      );
      if (!response.ok) return null;
      return await response.json();
    } catch {
      return null;
    }
  };

  const downloadApprovalPdf = async () => {
    const market = LANGUAGE_TO_MARKET[language];
    const shortlisted = creatorResults.filter((creator) => creator.market === market.code);
    const marketColor = MARKET_COLORS[market.code] || INDIGO;

    const [frameDataUrl, forecast] = await Promise.all([
      videoResult ? captureFirstFrame(videoResult.downloadUrl) : Promise.resolve(null),
      shortlisted.length > 0
        ? fetchForecast(market.code, shortlisted.map((c) => c.row_id))
        : Promise.resolve(null)
    ]);
    const forecastByRowId = Object.fromEntries(
      (forecast?.per_creator || []).map((f) => [f.row_id, f])
    );
    const hasKpiData = Boolean(forecast?.per_creator?.length);
    const noMatch = Boolean(forecast?.no_match_markets?.includes(market.code));
    const reference = forecast?.reference;
    const hasReferenceData = Boolean(reference?.per_creator?.length);

    const doc = new jsPDF();
    const pageWidth = doc.internal.pageSize.getWidth();
    const margin = 14;

    // Header band
    doc.setFillColor(...INDIGO);
    doc.rect(0, 0, pageWidth, 32, "F");
    doc.setTextColor(255, 255, 255);
    doc.setFontSize(18);
    doc.text("Campaign Approval Summary", margin, 15);
    doc.setFontSize(10);
    doc.setTextColor(224, 224, 255);
    doc.text(
      `${analysisResult?.campaign_name || "Untitled campaign"} - Generated ${new Date().toLocaleString()}`,
      margin,
      23
    );

    let cursorY = 42;

    // Video cover thumbnail (left) + campaign facts (right)
    const thumbW = frameDataUrl ? 60 : 0;
    const thumbH = 80;
    if (frameDataUrl) {
      doc.setDrawColor(230, 230, 235);
      doc.roundedRect(margin, cursorY, thumbW, thumbH, 2, 2, "S");
      doc.addImage(frameDataUrl, "JPEG", margin, cursorY, thumbW, thumbH);
      doc.setFontSize(8);
      doc.setTextColor(140);
      doc.text("Localized video - first frame", margin, cursorY + thumbH + 5);
    }

    const factsX = frameDataUrl ? margin + thumbW + 8 : margin;
    const factsW = pageWidth - factsX - margin;
    autoTable(doc, {
      startY: cursorY,
      margin: { left: factsX },
      tableWidth: factsW,
      theme: "plain",
      styles: { fontSize: 10, cellPadding: 1.5 },
      body: [
        ["Target market", `${market.name} (${market.code})`],
        ["Language", language],
        ["Campaign period", analysisResult
          ? `${analysisResult.campaign_period?.start_date || "N/A"} - ${analysisResult.campaign_period?.end_date || "N/A"}`
          : "N/A"],
        ["Total creators (this market)", String(marketPoolSizes[market.code] ?? "N/A")],
        ["Shortlisted creators (this market)", String(shortlisted.length)]
      ],
      columnStyles: { 0: { fontStyle: "bold", textColor: SLATE, cellWidth: factsW * 0.45 } }
    });

    cursorY = Math.max(cursorY + thumbH + 10, doc.lastAutoTable.finalY + 8);

    // KPI stat tiles - same four measured KPIs as the live dashboard
    // (VTR, saves/1K, brand recall lift, share of voice), averaged across
    // this market's shortlist. CreatorKpiAgent's measured demo campaign
    // only covers 100 of the full 1000-creator pool, so a real shortlist
    // frequently has zero overlap with it - when that happens, fall back
    // to the dataset-wide reference totals for this market (clearly
    // labeled) rather than showing a bare "N/A".
    const statsSource = hasKpiData ? forecast.totals : hasReferenceData ? reference.totals : null;
    const tileSuffix = hasKpiData ? "" : " (reference)";
    const tiles = [
      { label: `Avg VTR${tileSuffix}`, value: statsSource ? `${statsSource.avg_vtr.toFixed(1)}%` : "N/A" },
      { label: `Avg saves / 1,000 views${tileSuffix}`, value: statsSource ? statsSource.avg_saves_per_1k.toFixed(1) : "N/A" },
      { label: `Avg brand recall lift${tileSuffix}`, value: statsSource ? `+${statsSource.avg_brand_recall_lift.toFixed(1)}pp` : "N/A" },
      { label: `Avg share of voice${tileSuffix}`, value: statsSource ? `${statsSource.avg_share_of_voice.toFixed(1)}%` : "N/A" }
    ];
    const tileGap = 4;
    const tileW = (pageWidth - margin * 2 - tileGap * (tiles.length - 1)) / tiles.length;
    const tileH = 20;
    tiles.forEach((tile, index) => {
      const x = margin + index * (tileW + tileGap);
      doc.setFillColor(245, 245, 250);
      doc.roundedRect(x, cursorY, tileW, tileH, 2, 2, "F");
      doc.setFontSize(7.5);
      doc.setTextColor(110);
      doc.text(tile.label, x + 3, cursorY + 7, { maxWidth: tileW - 6 });
      doc.setFontSize(13);
      doc.setTextColor(...SLATE);
      doc.text(String(tile.value), x + 3, cursorY + 15.5);
    });
    cursorY += tileH + 10;

    // Composite KPI score bar chart (same composite score as the live
    // dashboard's own chart - average percentile across VTR, saves/1K,
    // brand recall lift, and share of voice). Falls back to a labeled
    // reference set of dataset-wide top measured creators when none of
    // this market's shortlisted creators have measured KPI data.
    const kpiCreators = shortlisted.filter((creator) => forecastByRowId[creator.row_id]);
    const barRows = hasKpiData
      ? kpiCreators.map((creator) => ({
          label: creator.display_name || creator.creator_name || "N/A",
          score: forecastByRowId[creator.row_id].composite_score
        }))
      : hasReferenceData
      ? reference.per_creator.map((c) => ({ label: c.creator_name, score: c.composite_score }))
      : [];

    if (noMatch && shortlisted.length > 0) {
      doc.setFontSize(9);
      doc.setTextColor(180, 95, 20);
      doc.text(
        `No measured campaign KPI data for this market's shortlisted creators - CreatorKpiAgent's demo campaign only measured 100 of the full 1000-creator pool.${hasReferenceData ? " Showing reference creators from that measured set below." : ""}`,
        margin,
        cursorY,
        { maxWidth: pageWidth - margin * 2 }
      );
      cursorY += 10;
    }

    if (barRows.length > 0) {
      doc.setFontSize(12);
      doc.setTextColor(...SLATE);
      doc.text(hasKpiData ? "Composite KPI score by creator" : "Composite KPI score - reference creators (not this shortlist)", margin, cursorY);
      cursorY += 5;

      const rowH = 7;
      const labelW = 45;
      const barAreaW = pageWidth - margin * 2 - labelW - 20;
      barRows
        .slice()
        .sort((a, b) => b.score - a.score)
        .forEach(({ label, score }) => {
          const barW = Math.max(1, (score / 100) * barAreaW);
          doc.setFontSize(8);
          doc.setTextColor(60);
          doc.text(label.slice(0, 24), margin, cursorY + rowH / 2 + 1.5, { maxWidth: labelW - 2 });
          doc.setFillColor(...marketColor);
          doc.roundedRect(margin + labelW, cursorY, barW, rowH - 2, 1, 1, "F");
          doc.setFontSize(7.5);
          doc.setTextColor(90);
          doc.text(score.toFixed(1), margin + labelW + barW + 2, cursorY + rowH / 2 + 1.5);
          cursorY += rowH;
        });
      cursorY += 6;
    }

    if (cursorY > doc.internal.pageSize.getHeight() - 60) {
      doc.addPage();
      cursorY = 16;
    }

    doc.setFontSize(12);
    doc.setTextColor(...SLATE);
    doc.text("Shortlisted creators & KPIs", margin, cursorY);

    autoTable(doc, {
      startY: cursorY + 4,
      head: [["Creator", "Handle", "Match score", "VTR %", "Saves/1K", "Recall lift (pp)", "SOV %"]],
      body: shortlisted.map((creator) => {
        const kpi = forecastByRowId[creator.row_id];
        return [
          creator.display_name || creator.creator_name || "N/A",
          creator.handle || "N/A",
          creator.campaign_match_score ?? "N/A",
          kpi ? `${kpi.vtr.toFixed(1)}%` : "N/A",
          kpi ? kpi.saves_per_1k.toFixed(1) : "N/A",
          kpi ? `+${kpi.brand_recall_lift.toFixed(1)}` : "N/A",
          kpi ? `${kpi.share_of_voice.toFixed(1)}%` : "N/A"
        ];
      }),
      styles: { fontSize: 9 },
      headStyles: { fillColor: SLATE },
      alternateRowStyles: { fillColor: [249, 249, 252] }
    });

    const safeMarket = market.code.toLowerCase();
    doc.save(`campaign-approval-${safeMarket}-${Date.now()}.pdf`);
  };

  const handleConfirmApprove = async () => {
    setIsGeneratingPdf(true);
    try {
      await downloadApprovalPdf();
      setIsApproved(true);
      setShowApproveConfirm(false);
    } finally {
      setIsGeneratingPdf(false);
    }
  };

  const targetMarket = LANGUAGE_TO_MARKET[language];
  const briefMarket = analysisResult?.markets.find(
    (market) => market.market_code === targetMarket.code
  );
  const shortlistedForLanguage = creatorResults.filter(
    (creator) => creator.market === targetMarket.code
  );
  const reserveForLanguage = reserveResults.filter(
    (creator) => creator.market === targetMarket.code
  );
  const visibleCreators =
    activeCreatorTab === "Shortlisted" ? shortlistedForLanguage : reserveForLanguage;

  return (
    <div className="p-8 space-y-8">

      {/* Welcome section */}
      <div>
        <p className="text-sm font-medium text-indigo-600">
          CREATOR INTELLIGENCE WORKSPACE
        </p>

        <h1 className="text-3xl font-bold text-gray-900 mt-2">
          Create a localized campaign
        </h1>

        <p className="text-gray-500 mt-2">
          Upload your campaign brief and master video, pick the market
          you're targeting, and get the matching creators and a
          ready-to-use localized video in one pass.
        </p>
      </div>

      {/* Single combined workflow */}
      <div className="bg-white border border-gray-200 rounded-2xl p-6 space-y-6">
        <div className="grid grid-cols-2 gap-6">
          <div>
            <div className="flex items-center gap-3 mb-3">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center bg-indigo-50 text-indigo-600">
                <FileText size={20} />
              </div>
              <div>
                <h2 className="font-semibold">Campaign brief</h2>
                <p className="text-xs text-gray-500">PDF files only</p>
              </div>
            </div>
            <FileSlot
              file={briefFile}
              onFileSelect={setBriefFile}
              accept=".pdf,application/pdf"
              hint="PDF files only"
              accentText="text-indigo-600"
              accentHover="border-indigo-400"
              accentBg="bg-indigo-50"
            />
          </div>

          <div>
            <div className="flex items-center gap-3 mb-3">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center bg-teal-50 text-teal-600">
                <Video size={20} />
              </div>
              <div>
                <h2 className="font-semibold">Master video</h2>
                <p className="text-xs text-gray-500">MP4, MOV and AVI files</p>
              </div>
            </div>
            <FileSlot
              file={videoFile}
              onFileSelect={setVideoFile}
              accept="video/mp4,video/quicktime,video/x-msvideo"
              hint="MP4, MOV and AVI files"
              accentText="text-teal-600"
              accentHover="border-teal-400"
              accentBg="bg-teal-50"
            />
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3 pt-2 border-t border-gray-100">
          <div>
            <label className="text-xs font-medium text-gray-500">Aspect ratio</label>
            <select
              value={aspectRatio}
              onChange={(event) => setAspectRatio(event.target.value)}
              className="mt-1 w-full border border-gray-300 rounded-lg p-2 text-sm"
            >
              <option value="16:9">16:9</option>
              <option value="9:16">9:16</option>
              <option value="1:1">1:1</option>
              <option value="4:5">4:5</option>
            </select>
          </div>

          <div>
            <label className="text-xs font-medium text-gray-500">Duration</label>
            <select
              value={targetDuration}
              onChange={(event) => setTargetDuration(parseInt(event.target.value, 10))}
              className="mt-1 w-full border border-gray-300 rounded-lg p-2 text-sm"
            >
              <option value={6}>6 seconds</option>
              <option value={15}>15 seconds</option>
            </select>
          </div>

          <div>
            <label className="text-xs font-medium text-gray-500">Language / market</label>
            <select
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              className="mt-1 w-full border border-gray-300 rounded-lg p-2 text-sm"
            >
              {Object.entries(LANGUAGE_TO_MARKET).map(([lang, market]) => (
                <option key={lang} value={lang}>
                  {lang} ({market.code})
                </option>
              ))}
            </select>
          </div>
        </div>

        <label className="flex items-center gap-2 text-sm text-gray-600 pt-1">
          <input
            type="checkbox"
            checked={dubAudio}
            onChange={(event) => setDubAudio(event.target.checked)}
            className="rounded border-gray-300"
          />
          Also dub the video's speech audio into {language} (adds extra processing time)
        </label>

        <button
          type="button"
          disabled={!briefFile || !videoFile || isSubmitting}
          onClick={handleGenerateCampaign}
          className="w-full bg-indigo-600 hover:bg-indigo-700 disabled:bg-gray-300 disabled:cursor-not-allowed text-white rounded-lg py-3 text-sm font-medium flex items-center justify-center gap-2"
        >
          {isSubmitting ? "Generating..." : "Generate campaign"}
          <ArrowRight size={17} />
        </button>
      </div>

      {isSubmitting && (
        <div className="bg-indigo-50 border border-indigo-200 p-6 rounded-xl">
          <div className="flex items-center gap-3">
            <Sparkles className="text-indigo-600 animate-pulse" />
            <div>
              <h3 className="font-semibold text-indigo-900">Generating your campaign</h3>
              <p className="text-sm text-indigo-700 mt-1">
                {statusMessage || "Working..."}
              </p>
            </div>
          </div>
        </div>
      )}

      {campaignError && (
        <div className="bg-red-50 border border-red-200 text-red-700 p-4 rounded-xl">
          Campaign analysis: {campaignError}
        </div>
      )}

      {videoError && (
        <div className="bg-red-50 border border-red-200 text-red-700 p-4 rounded-xl">
          Video localization: {videoError}
        </div>
      )}

      {analysisResult && (
        <div className="bg-white border border-gray-200 rounded-2xl p-6 space-y-5">
          <div>
            <h2 className="text-xl font-semibold">AI Campaign Analysis</h2>
            <p className="text-sm text-gray-500">
              Generated by Campaign Requirement Analyst
            </p>
          </div>

          <h3 className="text-lg font-semibold">{analysisResult.campaign_name}</h3>
          <p className="text-sm text-gray-600">{analysisResult.campaign_objective}</p>

          <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
            <div className="bg-gray-50 p-4 rounded-xl">
              <p className="text-xs text-gray-500">Target Market ({language})</p>
              <p className="text-2xl font-bold">
                {briefMarket ? briefMarket.market_code : targetMarket.code}
              </p>
            </div>
            <div className="bg-gray-50 p-4 rounded-xl">
              <p className="text-xs text-gray-500">Total Creators (this market)</p>
              <p className="text-2xl font-bold">
                {marketPoolSizes[targetMarket.code] ?? "N/A"}
              </p>
            </div>
            <div className="bg-gray-50 p-4 rounded-xl">
              <p className="text-xs text-gray-500">Required Creators (this market)</p>
              <p className="text-2xl font-bold">
                {briefMarket ? briefMarket.required_creators : "N/A"}
              </p>
            </div>
            <div className="bg-gray-50 p-4 rounded-xl">
              <p className="text-xs text-gray-500">Start Date</p>
              <p className="font-semibold mt-1">{analysisResult.campaign_period.start_date}</p>
            </div>
            <div className="bg-gray-50 p-4 rounded-xl">
              <p className="text-xs text-gray-500">End Date</p>
              <p className="font-semibold mt-1">{analysisResult.campaign_period.end_date}</p>
            </div>
          </div>

          <p className="text-xs text-gray-400">
            Brief covers {analysisResult.markets.length} market
            {analysisResult.markets.length === 1 ? "" : "s"} overall (
            {analysisResult.markets.reduce((sum, market) => sum + market.required_creators, 0)}{" "}
            creators across all of them) - the figures above are scoped to {language} only,
            matching the creator list and video below.
          </p>

          {!briefMarket && (
            <p className="text-xs text-amber-600">
              The campaign brief doesn't mention a {targetMarket.name} ({targetMarket.code})
              market - showing the dataset-wide shortlist for it instead of a brief-stated target.
            </p>
          )}
        </div>
      )}

      {videoResult && (
        <div className="bg-white border border-gray-200 rounded-2xl p-6 space-y-4">
          <div className="flex justify-center bg-gray-900 rounded-xl p-2">
            <video
              src={videoResult.downloadUrl}
              controls
              className="max-h-[70vh] max-w-full rounded-lg"
            />
          </div>

          <a
            href={videoResult.downloadUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center justify-center gap-2 bg-gray-900 text-white rounded-lg px-4 py-2.5 text-sm font-medium hover:bg-gray-800 w-full"
          >
            <Download size={16} />
            Download video
          </a>
        </div>
      )}

      {summary && (
        <div className="space-y-5">
          <div>
            <h2 className="text-2xl font-bold text-gray-900">
              Creators for {language} - {targetMarket.name}
            </h2>
            <p className="text-sm text-gray-500 mt-1">
              Scoped to the market matching the language you picked above,
              out of {summary.total_creators} creators considered overall
              ({summary.eligible_creators} eligible).
            </p>
          </div>

          <div className="flex gap-3">
            {["Shortlisted", "Reserve"].map((tab) => (
              <button
                key={tab}
                onClick={() => setActiveCreatorTab(tab)}
                className={`px-4 py-2 rounded-lg text-sm font-medium ${
                  activeCreatorTab === tab
                    ? "bg-blue-600 text-white"
                    : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                }`}
              >
                {tab} ({tab === "Shortlisted" ? shortlistedForLanguage.length : reserveForLanguage.length})
              </button>
            ))}

            <button
              type="button"
              onClick={() => setShowForecastDashboard(true)}
              disabled={shortlistedForLanguage.length === 0}
              className="ml-auto flex items-center gap-2 bg-gray-900 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-gray-800 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <BarChart3 size={16} />
              View full KPI dashboard
            </button>
          </div>

          <div className="bg-white border rounded-xl divide-y divide-gray-100">
            {visibleCreators.length === 0 && (
              <div className="text-center py-10 text-gray-500">
                No {activeCreatorTab.toLowerCase()} creators for {targetMarket.name}.
              </div>
            )}

            {visibleCreators.map((creator, index) => (
              <div
                key={creator.handle || index}
                className="flex items-center gap-4 px-4 py-3 hover:bg-gray-50 transition"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <p className="font-semibold text-gray-900 truncate">
                      {creator.display_name || creator.creator_name}
                    </p>
                    <p className="text-xs text-gray-400 shrink-0">
                      {creator.handle} · {creator.content_language}
                    </p>
                  </div>
                  {creator.recommendation_reasons?.length > 0 && (
                    <p
                      className="text-xs text-gray-500 truncate"
                      title={creator.recommendation_reasons.join(" ")}
                    >
                      {creator.recommendation_reasons[0]}
                    </p>
                  )}
                </div>

                <div className="hidden sm:flex items-center gap-5 shrink-0">
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Engagement</p>
                    <p className="text-sm font-medium">{formatPercentage(creator.engagement_rate)}</p>
                  </div>
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Home Mkt</p>
                    <p className="text-sm font-medium">{formatPercentage(creator.home_market_audience_pct)}</p>
                  </div>
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Subs</p>
                    <p className="text-sm font-medium">
                      {Number(creator.subscriber_count || 0).toLocaleString()}
                    </p>
                  </div>
                </div>

                <div className="text-center shrink-0 w-12">
                  <p className="text-[11px] text-gray-400">Score</p>
                  <p className="text-sm font-bold text-blue-600">
                    {creator.campaign_match_score ?? "N/A"}
                  </p>
                </div>

                {creator.channel_url && (
                  <a
                    href={creator.channel_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-gray-400 hover:text-blue-600 shrink-0"
                    title="View channel"
                  >
                    <ExternalLink size={16} />
                  </a>
                )}
              </div>
            ))}
          </div>

          <div className="bg-white border border-gray-200 rounded-2xl p-5 flex items-center justify-between gap-4">
            <div>
              <p className="font-semibold text-gray-900">
                {isApproved ? "Campaign approved" : "Ready for human approval"}
              </p>
              <p className="text-sm text-gray-500 mt-1">
                {isApproved
                  ? "Approval PDF has been downloaded. You can re-download it anytime."
                  : "Review the shortlisted creators and localized video above, then approve to lock in this campaign."}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowApproveConfirm(true)}
              disabled={!videoResult || shortlistedForLanguage.length === 0}
              className="shrink-0 flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:bg-gray-300 disabled:cursor-not-allowed text-white px-5 py-2.5 rounded-lg text-sm font-medium"
            >
              <ShieldCheck size={16} />
              {isApproved ? "Re-download approval PDF" : "Approve"}
            </button>
          </div>
        </div>
      )}

      {showApproveConfirm && (
        <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-6">
          <div className="bg-white rounded-2xl w-full max-w-md p-6 space-y-4">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-emerald-50 text-emerald-600 flex items-center justify-center">
                <ShieldCheck size={20} />
              </div>
              <h3 className="font-semibold text-lg">Approve this campaign?</h3>
            </div>
            <p className="text-sm text-gray-600">
              A PDF will be downloaded with the campaign details, the
              shortlisted creator list for {targetMarket.name} ({targetMarket.code}),
              and their KPIs - keep it as your approval record.
            </p>
            <div className="flex gap-3 pt-2">
              <button
                type="button"
                onClick={() => setShowApproveConfirm(false)}
                disabled={isGeneratingPdf}
                className="flex-1 border border-gray-300 text-gray-700 rounded-lg py-2.5 text-sm font-medium hover:bg-gray-50 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmApprove}
                disabled={isGeneratingPdf}
                className="flex-1 bg-emerald-600 hover:bg-emerald-700 disabled:bg-emerald-400 text-white rounded-lg py-2.5 text-sm font-medium"
              >
                {isGeneratingPdf ? "Preparing PDF..." : "Approve & download PDF"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showForecastDashboard && (
        <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-6">
          <div className="bg-white rounded-2xl w-full h-full max-w-6xl overflow-hidden flex flex-col">
            <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200">
              <p className="font-semibold">
                Creator Promotion KPI Dashboard - {targetMarket.name} ({targetMarket.code})
              </p>
              <button
                onClick={() => setShowForecastDashboard(false)}
                className="text-gray-500 hover:text-gray-800 text-sm"
              >
                Close ✕
              </button>
            </div>
            <iframe
              title="KPI dashboard"
              src={`api/kpi/dashboard?markets=${targetMarket.code}&row_ids=${shortlistedForLanguage
                .map((creator) => creator.row_id)
                .join(",")}`}
              className="flex-1 w-full"
            />
          </div>
        </div>
      )}

      {/* How it works */}
      <div>
        <h2 className="font-semibold text-lg">How it works</h2>

        <div className="grid grid-cols-3 gap-5 mt-4">
          {[
            {
              icon: FileText,
              title: "Upload",
              description: "Provide your campaign brief and approved video together."
            },
            {
              icon: Sparkles,
              title: "AI Analysis",
              description: "AI agents analyse requirements, content and creative opportunities."
            },
            {
              icon: Globe,
              title: "Discover & Localize",
              description: "Get the matching creators and a market-ready video variant."
            }
          ].map((step, index) => {
            const Icon = step.icon;

            return (
              <div
                key={step.title}
                className="bg-white border border-gray-200 rounded-xl p-5"
              >
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center">
                    <Icon size={21} />
                  </div>
                  <span className="text-xs text-gray-400">
                    STEP 0{index + 1}
                  </span>
                </div>

                <h3 className="font-semibold mt-4">{step.title}</h3>
                <p className="text-sm text-gray-500 mt-2">
                  {step.description}
                </p>
              </div>
            );
          })}
        </div>
      </div>

    </div>
  );
}
