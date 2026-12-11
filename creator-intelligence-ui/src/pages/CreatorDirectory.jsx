
import { useEffect, useMemo, useState } from "react";
import {
  Search,
  Users,
  Globe,
  TrendingUp,
  ExternalLink,
  SlidersHorizontal,
  RefreshCw
} from "lucide-react";

export default function CreatorDirectory() {
  const [creators, setCreators] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [search, setSearch] = useState("");
  const [market, setMarket] = useState("");
  const [language, setLanguage] = useState("");
  const [niche, setNiche] = useState("");
  const [brandSafety, setBrandSafety] = useState("");
  const [sortBy, setSortBy] = useState("subscriber_count");

  useEffect(() => {
    const fetchCreators = async () => {
      setLoading(true);
      setError("");

      try {
        const params = new URLSearchParams({
          search,
          market,
          language,
          niche,
          brand_safety: brandSafety,
          sort_by: sortBy
        });

        const response = await fetch(
          `api/creators?${params.toString()}`
        );

        if (!response.ok) {
          throw new Error("Unable to load creator directory");
        }

        const data = await response.json();
        setCreators(data.creators || []);
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    };

    const timeout = setTimeout(fetchCreators, 300);
    return () => clearTimeout(timeout);
  }, [search, market, language, niche, brandSafety, sortBy]);

  const formatNumber = (value) => {
    const number = Number(value || 0);
    return number.toLocaleString("en-IN");
  };

  const formatPercentage = (value) => {
    if (value === null || value === undefined || value === "") {
      return "N/A";
    }

    const number = Number(value);
    if (Number.isNaN(number)) return "N/A";

    return `${(number <= 1 ? number * 100 : number).toFixed(1)}%`;
  };

  const marketCount = useMemo(
    () => new Set(creators.map((creator) => creator.market)).size,
    [creators]
  );

  const resetFilters = () => {
    setSearch("");
    setMarket("");
    setLanguage("");
    setNiche("");
    setBrandSafety("");
    setSortBy("subscriber_count");
  };

  return (
    <div className="p-8 space-y-7">

      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">
            Creator Directory
          </h1>
          <p className="text-gray-500 mt-2">
            Explore and manage your global creator repository.
          </p>
        </div>

        <button
          onClick={resetFilters}
          className="border rounded-lg px-4 py-2.5 text-sm flex items-center gap-2 hover:bg-gray-50"
        >
          <RefreshCw size={16} />
          Reset filters
        </button>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">

        <div className="bg-white border rounded-xl p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-500">Matching Creators</p>
            <Users className="text-indigo-600" size={21} />
          </div>
          <h2 className="text-3xl font-bold mt-3">
            {creators.length}
          </h2>
        </div>

        <div className="bg-white border rounded-xl p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-500">Markets Represented</p>
            <Globe className="text-teal-600" size={21} />
          </div>
          <h2 className="text-3xl font-bold mt-3">
            {marketCount}
          </h2>
        </div>

        <div className="bg-white border rounded-xl p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-500">Average Engagement</p>
            <TrendingUp className="text-green-600" size={21} />
          </div>
          <h2 className="text-3xl font-bold mt-3">
            {creators.length
              ? formatPercentage(
                  creators.reduce(
                    (sum, creator) =>
                      sum + Number(creator.engagement_rate || 0),
                    0
                  ) / creators.length
                )
              : "N/A"}
          </h2>
        </div>

      </div>

      {/* Filters */}
      <div className="bg-white border rounded-2xl p-5 space-y-4">

        <div className="flex items-center gap-2 font-semibold">
          <SlidersHorizontal size={19} />
          Search and filters
        </div>

        <div className="relative">
          <Search
            className="absolute left-3 top-3 text-gray-400"
            size={18}
          />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search creator name or handle..."
            className="w-full border rounded-lg pl-10 pr-4 py-3 text-sm outline-none focus:ring-2 focus:ring-indigo-100"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">

          <select
            value={market}
            onChange={(e) => setMarket(e.target.value)}
            className="border rounded-lg p-3 text-sm"
          >
            <option value="">All markets</option>
            <option value="GB">United Kingdom</option>
            <option value="BR">Brazil</option>
            <option value="AE">UAE</option>
            <option value="IN">India</option>
            <option value="JP">Japan</option>
          </select>

          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="border rounded-lg p-3 text-sm"
          >
            <option value="">All languages</option>
            <option value="en">English</option>
            <option value="pt">Portuguese</option>
            <option value="ar">Arabic</option>
            <option value="hi">Hindi</option>
            <option value="ja">Japanese</option>
          </select>

          <select
            value={niche}
            onChange={(e) => setNiche(e.target.value)}
            className="border rounded-lg p-3 text-sm"
          >
            <option value="">All niches</option>
            <option value="Skincare">Skincare</option>
            <option value="Other">Other</option>
          </select>

          <select
            value={brandSafety}
            onChange={(e) => setBrandSafety(e.target.value)}
            className="border rounded-lg p-3 text-sm"
          >
            <option value="">All brand safety</option>
            <option value="low risk">Low risk</option>
            <option value="medium risk">Medium risk</option>
            <option value="high risk">High risk</option>
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="border rounded-lg p-3 text-sm"
          >
            <option value="subscriber_count">Most subscribers</option>
            <option value="engagement_rate">Highest engagement</option>
            <option value="average_views_per_video">Most average views</option>
          </select>

        </div>
      </div>

      {/* Results */}
      <div>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">
            Creator Profiles
          </h2>
          <span className="text-sm text-gray-500">
            {creators.length} results
          </span>
        </div>

        {loading ? (
          <div className="bg-white border rounded-xl p-10 text-center text-gray-500">
            Loading creator database...
          </div>
        ) : error ? (
          <div className="bg-red-50 border border-red-200 rounded-xl p-5 text-red-700">
            {error}
          </div>
        ) : creators.length === 0 ? (
          <div className="bg-white border rounded-xl p-10 text-center text-gray-500">
            No creators found. Try changing your filters.
          </div>
        ) : (

          <div className="bg-white border rounded-xl divide-y divide-gray-100">

            {creators.map((creator, index) => (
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
                  <div className="flex flex-wrap items-center gap-2 mt-1">
                    {creator.skincare_niche && (
                      <span className="bg-teal-50 text-teal-700 text-xs px-2 py-0.5 rounded-full">
                        Skincare
                      </span>
                    )}
                    <span className="bg-gray-100 text-gray-600 text-xs px-2 py-0.5 rounded-full">
                      {creator.brand_safety_rating || "Safety not rated"}
                    </span>
                    {creator.audience_top_interest && (
                      <span className="text-xs text-gray-400 truncate">
                        Audience interest: {creator.audience_top_interest}
                      </span>
                    )}
                  </div>
                </div>

                <div className="hidden sm:flex items-center gap-5 shrink-0">
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Subs</p>
                    <p className="text-sm font-medium">{formatNumber(creator.subscriber_count)}</p>
                  </div>
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Engagement</p>
                    <p className="text-sm font-medium">{formatPercentage(creator.engagement_rate)}</p>
                  </div>
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Avg Views</p>
                    <p className="text-sm font-medium">{formatNumber(creator.average_views_per_video)}</p>
                  </div>
                  <div className="text-center w-16">
                    <p className="text-[11px] text-gray-400">Home Mkt</p>
                    <p className="text-sm font-medium">{formatPercentage(creator.home_market_audience_pct)}</p>
                  </div>
                </div>

                <span className="bg-indigo-50 text-indigo-700 text-xs px-3 py-1 rounded-full whitespace-nowrap shrink-0">
                  {creator.market}
                </span>

                {creator.channel_url && (
                  <a
                    href={creator.channel_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-gray-400 hover:text-indigo-600 shrink-0"
                    title="View channel"
                  >
                    <ExternalLink size={16} />
                  </a>
                )}
              </div>
            ))}

          </div>
        )}
      </div>

    </div>
  );
}
