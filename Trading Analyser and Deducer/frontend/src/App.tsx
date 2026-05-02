import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Layout } from '@/components/layout/Layout'
import Dashboard          from '@/pages/Dashboard'
import StrategyAnalyzer   from '@/pages/StrategyAnalyzer'
import Backtester         from '@/pages/Backtester'
import StrategyComparator from '@/pages/StrategyComparator'
import DealsIntelligence  from '@/pages/DealsIntelligence'
import OptionsBuilder     from '@/pages/OptionsBuilder'
import MacroIntelligence  from '@/pages/MacroIntelligence'
import FundamentalAnalysis    from '@/pages/FundamentalAnalysis'
import Explore                from '@/pages/Explore'
import CompanyIntelligence    from '@/pages/CompanyIntelligence'
import NewsIntelligence       from '@/pages/NewsIntelligence'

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
            <Route path="compare"     element={<StrategyComparator/>}/>
            <Route path="deals"       element={<DealsIntelligence/>}/>
            <Route path="options"     element={<OptionsBuilder/>}/>
            <Route path="macro"       element={<MacroIntelligence/>}/>
            <Route path="fundamental" element={<FundamentalAnalysis/>}/>
            <Route path="explore"     element={<Explore/>}/>
            <Route path="company"     element={<CompanyIntelligence/>}/>
            <Route path="news"        element={<NewsIntelligence/>}/>
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
