import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { UploadPage } from '@/pages/UploadPage'

const MbomPage = lazy(async () => {
  const m = await import('@/pages/MbomPage')
  return { default: m.MbomPage }
})

const ResolvePage = lazy(async () => {
  const m = await import('@/pages/ResolvePage')
  return { default: m.ResolvePage }
})

function Fallback() {
  return (
    <div className="vinyas-app-shell flex min-h-screen items-center justify-center text-sm text-zinc-500 dark:text-zinc-400">
      Loading…
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<Fallback />}>
        <Routes>
          <Route path="/" element={<UploadPage />} />
          <Route path="/mbom" element={<MbomPage />} />
          <Route path="/resolve" element={<ResolvePage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
