import { Skeleton } from '@/components/ui/Spinner'
import PlotlyImport from 'react-plotly.js'

// react-plotly.js is a CJS bundle with __esModule:true.
// Vite/Rolldown may resolve the import as the full exports object instead of .default.
// This guard handles both cases: direct component OR { default: component }.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const Plot: any = typeof PlotlyImport === 'function' ? PlotlyImport : (PlotlyImport as any).default

const DARK_LAYOUT: Record<string, any> = {
  paper_bgcolor: 'transparent',
  plot_bgcolor:  'transparent',
  font: { family: "'JetBrains Mono', 'Inter', sans-serif", color: '#334155', size: 11 },
  margin: { l: 55, r: 20, t: 10, b: 45, pad: 0 },
  showlegend: false,
  xaxis: {
    gridcolor: '#e2e8f0', gridwidth: 1,
    linecolor: '#cbd5e1', tickcolor: '#cbd5e1',
    zeroline: false,
  },
  yaxis: {
    gridcolor: '#e2e8f0', gridwidth: 1,
    linecolor: '#cbd5e1', tickcolor: '#cbd5e1',
    zeroline: false,
  },
  hoverlabel: {
    bgcolor: '#ffffff',
    bordercolor: '#cbd5e1',
    font: { family: "'JetBrains Mono', monospace", color: '#0f172a', size: 12 },
  },
}

interface PlotlyChartProps {
  data: any[]
  layout?: Record<string, any>
  height?: number
  className?: string
  config?: Record<string, any>
}

export function PlotlyChart({ data, layout = {}, height = 300, className, config = {} }: PlotlyChartProps) {
  const mergedLayout = {
    ...DARK_LAYOUT,
    ...layout,
    height,
    xaxis: { ...DARK_LAYOUT.xaxis, ...(layout.xaxis ?? {}) },
    yaxis: { ...DARK_LAYOUT.yaxis, ...(layout.yaxis ?? {}) },
  }

  if (!data || data.length === 0) {
    return <Skeleton className={`w-full ${className ?? ''}`} style={{ height }}/>
  }

  return (
    <Plot
      data={data}
      layout={mergedLayout}
      config={{
        displayModeBar: true,
        displaylogo: false,
        modeBarButtonsToRemove: ['lasso2d', 'select2d', 'toImage'],
        responsive: true,
        ...config,
      }}
      style={{ width: '100%', height }}
      useResizeHandler
    />
  )
}
