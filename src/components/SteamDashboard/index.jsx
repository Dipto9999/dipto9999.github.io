import { useMemo, useEffect, useState } from 'react';
import { VegaLite } from 'react-vega';

import defaultGames from "../../assets/data/games/Charts/Dipto_9999_Games_Dashboard_Standard.json";
import portraitGames from "../../assets/data/games/Charts/Dipto_9999_Games_Dashboard_Portrait.json";
import landscapeGames from "../../assets/data/games/Charts/Dipto_9999_Games_Dashboard_Landscape.json";
import tabletGames from "../../assets/data/games/Charts/Dipto_9999_Games_Dashboard_Tablet.json";
import useTouchLayout from '../useTouchLayout';

import './index.scss';

const chartContainerStyle = {
  display: 'flex',
  justifyContent: 'center',
  alignItems: 'center',
  width: '100%',
};

const PIE_COLORS = [
  "#00008B", "#FF4500", "#32CD32", "#C2185B",
  "#00CED1", "#FFD700", "#7B1FA2", "#2E8B57",
  "#FF8C00", "#4682B4",
];

const TROPHY_ORDER = ['Platinum', 'Gold', 'Silver', 'Bronze'];

const getGamesSpec = (width, height) => {
  if (width <= 550 && height >= width) return portraitGames; // Mobile Portrait
  if (width <= 900 && width > height) return landscapeGames;  // Mobile Landscape
  if (width <= 1440) return tabletGames; // Tablet / Laptop
  return defaultGames; // Wide Desktop
};

const datasetRows = (spec) => Object.values(spec?.datasets || {}).filter(Array.isArray);

const extractMetric = (spec, metric) => {
  const rows = datasetRows(spec).find((data) => data[0]?.Metric === metric);
  return rows?.[0]?.Value ?? null;
};

const extractTopGames = (spec) => {
  const rows = datasetRows(spec).find((data) => data[0]?.playtime_forever != null && data[0]?.name);
  if (!rows) return [];
  return [...rows]
    .sort((a, b) => b.playtime_forever - a.playtime_forever)
    .map((row, idx) => ({
      ...row,
      color: PIE_COLORS[idx % PIE_COLORS.length],
    }));
};

const extractTrophies = (spec) => {
  const rows = datasetRows(spec).find((data) => data[0]?.type && data[0]?.count != null);
  return rows ? [...rows] : [];
};

const GamesTouch = ({ games, trophies, steamLevel, psnLevel, played }) => {
  const maxHrs = Math.max(...games.map((game) => game.playtime_forever), 1);
  const trophyLine = [...trophies]
    .sort((a, b) => TROPHY_ORDER.indexOf(a.type) - TROPHY_ORDER.indexOf(b.type))
    .map((trophy) => `${trophy.count} ${trophy.type}`)
    .join('  ·  ');

  return (
    <div className = "games-touch">
      <h2 className = "touch-title">Dipto9999's Games</h2>

      <div className = "games-touch-hero">
        <div className = "games-touch-stat">
          <strong>{steamLevel ?? '—'}</strong>
          <span>Steam Lvl</span>
        </div>
        <div className = "games-touch-stat">
          <strong>{psnLevel ?? '—'}</strong>
          <span>PSN Lvl</span>
        </div>
        <div className = "games-touch-stat">
          <strong>{played ?? '—'}</strong>
          <span>Games</span>
        </div>
      </div>
      {trophyLine && (
        <p className = "games-trophy-line">
          <span>PSN</span> {trophyLine}
        </p>
      )}

      <h3 className = "touch-section-title">Top Games by Playtime</h3>
      <ol className = "games-bars">
        {games.map((game) => (
          <li className = "games-bar" key = {game.name}>
            <div className = "games-bar-meta">
              <span className = "games-bar-name">{game.name}</span>
              <span className = "games-bar-hours">{game.playtime_forever.toFixed(1)} hrs</span>
            </div>
            <div className = "games-bar-track" aria-hidden = "true">
              <div
                className = "games-bar-fill"
                style = {{
                  width: `${(game.playtime_forever / maxHrs) * 100}%`,
                  background: game.color,
                }}
              />
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
};

const SteamDashboard = () => {
  const touch = useTouchLayout();
  const [dimensions, setDimensions] = useState({
    width: window.innerWidth,
    height: window.innerHeight,
  });

  useEffect(() => {
    const handleResize = () => {
      setDimensions({
        width: window.innerWidth,
        height: window.innerHeight,
      });
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  const rawSpec = useMemo(
    () => getGamesSpec(dimensions.width, dimensions.height),
    [dimensions]
  );

  const spec = useMemo(() => JSON.parse(JSON.stringify(rawSpec)), [rawSpec]);
  const topGames = extractTopGames(rawSpec);
  const trophies = extractTrophies(rawSpec);

  if (touch) {
    return (
      <div className = "games-dashboard">
        <GamesTouch
          games = {topGames}
          trophies = {trophies}
          steamLevel = {extractMetric(rawSpec, 'Steam Level')}
          psnLevel = {extractMetric(rawSpec, 'PSN Level')}
          played = {extractMetric(rawSpec, 'Played')}
        />
      </div>
    );
  }

  return (
    <div className = "games-dashboard">
      <div className = "vega-chart games-chart" style = {chartContainerStyle}>
        <VegaLite spec = {spec} actions = {false} renderer = "svg" />
      </div>
    </div>
  );
};

export default SteamDashboard;
