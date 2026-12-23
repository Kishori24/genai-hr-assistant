import React from 'react'
import { createRoot } from 'react-dom/client'
import App, { consumeInviteFragment, consumeResetFragment } from './App'
import './style.css'

const initialReset = consumeResetFragment()
const initialInvite = consumeInviteFragment()

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App initialReset={initialReset} initialInvite={initialInvite} />
  </React.StrictMode>,
)
