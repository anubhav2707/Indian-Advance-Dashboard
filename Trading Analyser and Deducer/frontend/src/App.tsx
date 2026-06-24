import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Layout } from '@/components/layout/Layout'
import Dashboard          from '@/pages/Dashboard'
import StrategyAnalyzer   from '@/pages/StrategyAnalyzer'
import Backtester         from '@/pages/Backtester'
import DealsIntelligence  from '@/pages/DealsIntelligence'
import MacroIntelligence  from '@/pages/MacroIntelligence'
import RBIIntelligence     from '@/pages/RBIIntelligence'
import Explore                from '@/pages/Explore'
import CompanyIntelligence    from '@/pages/CompanyIntelligence'
import NewsIntelligence       from '@/pages/NewsIntelligence'
import LiveFeed               from '@/pages/LiveFeed'
import RiskAnalyser           from '@/pages/RiskAnalyser'
import AlertsCenter           from '@/pages/AlertsCenter'
import AnalystAnalysis        from '@/pages/AnalystAnalysis'
import StockNews             from '@/pages/StockNews'
import AIResearchMemory       from '@/pages/AIResearchMemory'
import NewsImpact             from '@/pages/NewsImpact'

const qc = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 30_000 } },
})

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout/>}>
            <Route index              element={<Dashboard/>}/>
            <Route path="analyze"     element={<StrategyAnalyzer/>}/>
            <Route path="backtest"    element={<Backtester/>}/>
            <Route path="compare"     element={<Navigate to="/backtest?tab=compare" replace/>}/>
            <Route path="deals"       element={<DealsIntelligence/>}/>
            <Route path="options"     element={<Navigate to="/backtest?tab=options" replace/>}/>
            <Route path="macro"       element={<MacroIntelligence/>}/>
            <Route path="rbi"         element={<RBIIntelligence/>}/>
            <Route path="fundamental" element={<Navigate to="/company" replace/>}/>
            <Route path="explore"     element={<Explore/>}/>
            <Route path="company"     element={<CompanyIntelligence/>}/>
            <Route path="news"        element={<NewsIntelligence/>}/>
            <Route path="live"        element={<LiveFeed/>}/>
            <Route path="risk"        element={<RiskAnalyser/>}/>
            <Route path="alerts"      element={<AlertsCenter/>}/>
            <Route path="analyst"     element={<AnalystAnalysis/>}/>
            <Route path="ai-memory"   element={<AIResearchMemory/>}/>
            <Route path="impact"      element={<NewsImpact/>}/>
            <Route path="stock-news"  element={<StockNews/>}/>
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
