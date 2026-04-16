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
  font: { family: "'JetBrains Mono', 'Inter', sans-serif", color: '#8896b8', size: 11 },
  margin: { l: 55, r: 20, t: 10, b: 45, pad: 0 },
  showlegend: false,
  xaxis: {
    gridcolor: '#1a2035', gridwidth: 1,
    linecolor: '#1a2035', tickcolor: '#1a2035',
    zeroline: false,
  },
  yaxis: {
    gridcolor: '#1a2035', gridwidth: 1,
    linecolor: '#1a2035', tickcolor: '#1a2035',
    zeroline: false,
  },
  hoverlabel: {
    bgcolor: '#0f1320',
    bordercolor: '#253050',
    font: { family: "'JetBrains Mono', monospace", color: '#e8eeff', size: 12 },
  },
}

interface PlotlyChartProps {
  data: any[]
  layout?: Record<string, any>
  height?: number
  className?: string
}

export function PlotlyChart({ data, layout = {}, height = 300, className }: PlotlyChartProps) {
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
      }}
      style={{ width: '100%', height }}
      useResizeHandler
    />
  )
}
