import { useEffect, useRef, useState } from 'react';

const integerFormat = new Intl.NumberFormat('vi-VN');
const compactFormat = new Intl.NumberFormat('vi-VN', { notation: 'compact', maximumFractionDigits: 1 });
const ticks = [0, 0.25, 0.5, 0.75, 1];

const formatVnd = (amount) => `${integerFormat.format(amount)} ₫`;

export default function FinancialChart({ rows, bars, line, balanceKey, selectedKey, onSelectRow }) {
  const [activeIndex, setActiveIndex] = useState(null);
  const [focusIndex, setFocusIndex] = useState(0);
  const [viewportWidth, setViewportWidth] = useState(0);
  const viewportRef = useRef(null);
  const hasRows = rows.length > 0;

  useEffect(() => {
    if (!hasRows) return;
    const observer = new ResizeObserver(([entry]) => setViewportWidth(Math.floor(entry.contentRect.width)));
    observer.observe(viewportRef.current);
    return () => observer.disconnect();
  }, [hasRows]);

  const hasActivePoint = activeIndex !== null;

  useEffect(() => {
    if (!hasActivePoint) return;
    function dismissTooltip(event) {
      if (event.key === 'Escape') setActiveIndex(null);
    }
    window.addEventListener('keydown', dismissTooltip);
    return () => window.removeEventListener('keydown', dismissTooltip);
  }, [hasActivePoint]);

  if (!hasRows) {
    return <p className="py-12 text-center text-sm text-gray-500">Chưa có dữ liệu trong khoảng thời gian đã chọn.</p>;
  }

  const active = rows[activeIndex];
  const selectedIndex = selectedKey ? rows.findIndex((row) => row.selectionKey === selectedKey) : -1;
  const width = Math.max(viewportWidth, 320, rows.length * 57 + 104);
  const height = 224;
  const left = 60;
  const right = line ? 32 : 16;
  const top = 14;
  const baseline = 192;
  const plotHeight = baseline - top;
  const plotWidth = width - left - right;
  const step = plotWidth / rows.length;
  const groupWidth = Math.min(step * 0.7, bars.length * 28);
  const barWidth = groupWidth / bars.length;
  const largestBar = rows.reduce((max, row) => Math.max(max, ...bars.map(({ key }) => row[key])), 1);
  const unit = 10 ** Math.floor(Math.log10(largestBar));
  const barMax = Math.ceil(largestBar / unit) * unit;
  const lineMax = line ? Math.ceil(rows.reduce((max, row) => Math.max(max, row[line.key]), 1) / 4) * 4 : 0;
  const getX = (index) => left + (index + 0.5) * step;
  const lineY = (row) => baseline - (row[line.key] / lineMax) * plotHeight;

  function handlePointKey(event, index) {
    const destinations = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: rows.length - 1 };
    if (!Object.hasOwn(destinations, event.key)) return;
    event.preventDefault();
    const next = Math.max(0, Math.min(rows.length - 1, destinations[event.key]));
    event.currentTarget.parentElement.children[next]?.focus();
  }

  const entries = [...bars, ...(line ? [line] : [])];
  const readValue = (row, series) => series === line ? `${integerFormat.format(row[series.key])} đơn` : formatVnd(row[series.key]);

  return (
    <div
      onPointerLeave={() => setActiveIndex(null)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setActiveIndex(null);
      }}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-semibold text-gray-600">
        {entries.map(({ key, label, color }) => (
          <span key={key} className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: color }} />
            {label}
          </span>
        ))}
      </div>
      <div className="my-3 flex min-h-16 items-center rounded-xl border border-gray-100 bg-gray-50 px-3 py-2 text-xs">
        {active ? (
          <div role="tooltip" className="flex flex-wrap items-center gap-x-4 gap-y-1 text-gray-700">
            <strong className="text-gray-950">{active.label}</strong>
            {entries.map((series) => (
              <span key={series.key}>{series.label} <b>{readValue(active, series)}</b></span>
            ))}
            {balanceKey && <span>Chênh lệch <b>{formatVnd(active[balanceKey])}</b></span>}
          </div>
        ) : (
          <span className="text-gray-500">
            {onSelectRow
              ? 'Rê chuột để xem chi tiết. Bấm hoặc nhấn Enter trên cột để lọc trạng thái đơn hàng.'
              : 'Rê chuột, chạm hoặc dùng phím mũi tên trên biểu đồ để xem chi tiết.'}
          </span>
        )}
      </div>
      <div ref={viewportRef} className="overflow-x-auto pb-1">
        <div className="relative" style={{ minWidth: width }}>
          <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="block h-56 w-full" aria-hidden="true">
            {ticks.map((ratio) => {
              const y = baseline - ratio * plotHeight;
              return (
                <g key={ratio}>
                  <line x1={left} x2={width - right} y1={y} y2={y} stroke="#e5e7eb" strokeDasharray={ratio ? '4 4' : undefined} />
                  <text x={left - 7} y={y + 3} textAnchor="end" className="fill-gray-500 text-[10px]">{compactFormat.format(barMax * ratio)}</text>
                  {line && <text x={width - right + 6} y={y + 3} className="fill-amber-700 text-[10px]">{lineMax * ratio}</text>}
                </g>
              );
            })}
            {active && (
              <rect x={getX(activeIndex) - step / 2} y={top} width={step} height={plotHeight} rx="5" fill="#ecfdf5" />
            )}
            {selectedIndex >= 0 && (
              <rect x={getX(selectedIndex) - step / 2 + 1} y={top} width={step - 2} height={plotHeight}
                rx="5" fill="#d1fae5" stroke="#059669" strokeWidth="1.5" />
            )}
            {rows.map((row, index) => (
              <g key={row.label}>
                {bars.map(({ key, color }, barIndex) => {
                  const barHeight = (row[key] / barMax) * plotHeight;
                  return (
                    <rect key={key} x={getX(index) - groupWidth / 2 + barIndex * barWidth + 1} y={baseline - barHeight}
                      width={barWidth - 2} height={barHeight} rx="4" fill={color} opacity={activeIndex === index ? 1 : 0.82} />
                  );
                })}
                <text x={getX(index)} y={height - 10} textAnchor="middle" className="fill-gray-600 text-[10px]">{row.axisLabel}</text>
              </g>
            ))}
            {line && (
              <g>
                <polyline fill="none" stroke={line.color} strokeWidth="2" strokeLinejoin="round"
                  points={rows.map((row, index) => `${getX(index)},${lineY(row)}`).join(' ')} />
                {rows.map((row, index) => (
                  <circle key={row.label} cx={getX(index)} cy={lineY(row)} r={activeIndex === index ? 5 : 3.5} fill="white" stroke={line.color} strokeWidth="2" />
                ))}
              </g>
            )}
          </svg>
          <div
            role="group"
            aria-label="Chi tiết từng kỳ trên biểu đồ"
            className="absolute flex"
            style={{ left: `${100 * left / width}%`, width: `${100 * plotWidth / width}%`, top, height: plotHeight }}
          >
            {rows.map((row, index) => (
              <button
                key={row.label}
                type="button"
                tabIndex={index === focusIndex ? 0 : -1}
                aria-pressed={onSelectRow && row.selectionKey ? index === selectedIndex : undefined}
                aria-label={[row.label, ...entries.map((series) => `${series.label} ${readValue(row, series)}`),
                  ...(balanceKey ? [`Chênh lệch ${formatVnd(row[balanceKey])}`] : [])].join(', ')}
                onPointerEnter={(event) => {
                  if (event.pointerType !== 'touch') setActiveIndex(index);
                }}
                onFocus={() => {
                  setFocusIndex(index);
                  setActiveIndex(index);
                }}
                onClick={() => {
                  setActiveIndex(index);
                  if (row.selectionKey) onSelectRow?.(row);
                }}
                onKeyDown={(event) => handlePointKey(event, index)}
                className={`min-w-0 flex-1 rounded-md focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-700 ${
                  onSelectRow && row.selectionKey ? 'cursor-pointer' : 'cursor-crosshair'
                }`}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
