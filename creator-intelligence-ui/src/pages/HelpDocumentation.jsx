import {
  BookOpen,
  FileText,
  Users,
  Globe,
  BarChart3,
  ShieldCheck
} from "lucide-react";

const sections = [
  {
    icon: FileText,
    title: "Campaign brief analysis",
    description:
      "Upload a campaign brief PDF and Crea10's Campaign Requirement Analyst agent reads it to extract the campaign name, objective, period, and how many creators are required per target market."
  },
  {
    icon: Users,
    title: "Creator shortlisting",
    description:
      "Creators are ranked per market against the brief's requirements and eligibility rules, producing a shortlist plus a reserve list with per-creator match scores and recommendation reasons."
  },
  {
    icon: Globe,
    title: "Video localization",
    description:
      "Your master video is analyzed scene-by-scene, on-screen text is detected and translated to the target market's language (brand and product names are always kept untouched), and speech audio can optionally be dubbed."
  },
  {
    icon: BarChart3,
    title: "KPI forecast dashboard",
    description:
      "Once creators are shortlisted, an interactive reach/engagement forecast dashboard is available, scoped to exactly the shortlisted creators for the selected market."
  },
  {
    icon: ShieldCheck,
    title: "Human approval checkpoint",
    description:
      "Before a campaign goes live, a human reviewer approves the shortlist and video from the dashboard. Approving downloads a PDF record with the campaign details, shortlisted creators, their KPIs, and a thumbnail of the localized video."
  }
];

export default function HelpDocumentation() {
  return (
    <div className="p-8 max-w-4xl">
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
          <BookOpen size={20} />
        </div>
        <h1 className="text-2xl font-bold text-gray-900">Help & Documentation</h1>
      </div>

      <p className="text-gray-500 mt-3">
        Crea10 is a creator intelligence workspace for running localized
        influencer campaigns. It turns a campaign brief and a master video
        into a market-ready creator shortlist and a localized video variant,
        then keeps a human in the loop before a campaign ships.
      </p>

      <div className="mt-8 space-y-5">
        {sections.map((section) => {
          const Icon = section.icon;
          return (
            <div
              key={section.title}
              className="bg-white border border-gray-200 rounded-xl p-5 flex gap-4"
            >
              <div className="w-10 h-10 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                <Icon size={20} />
              </div>
              <div>
                <h2 className="font-semibold text-gray-900">{section.title}</h2>
                <p className="text-sm text-gray-500 mt-1">{section.description}</p>
              </div>
            </div>
          );
        })}
      </div>

      <div className="mt-10 bg-gray-50 border border-gray-200 rounded-xl p-5">
        <h2 className="font-semibold text-gray-900">Getting started</h2>
        <ol className="text-sm text-gray-500 mt-2 space-y-1.5 list-decimal list-inside">
          <li>Go to Dashboard and upload a campaign brief PDF and a master video.</li>
          <li>Pick an aspect ratio, duration, and target language/market.</li>
          <li>Click Generate campaign - creators and the localized video are produced together.</li>
          <li>Review the shortlist and video, open the KPI forecast dashboard if needed.</li>
          <li>Click Approve to confirm and download the approval PDF.</li>
        </ol>
      </div>

      <p className="text-right text-xs text-gray-300 mt-10">
        Crea10 &middot; v1.0
      </p>
    </div>
  );
}
