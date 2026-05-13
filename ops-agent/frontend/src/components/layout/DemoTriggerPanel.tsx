// Demo trigger panel — slide-down with 7 scenario cards
import { useState, useRef, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import { HiveButton } from '@/components/hive/HiveButton'
import { HiveLoader } from '@/components/hive/HiveLoader'
import axios from 'axios'
import { api } from '@/api/client'
import { useQueryClient } from '@tanstack/react-query'

interface Scenario {
  key: string
  title: string
  service: string
  severity: 'P1' | 'P2'
  source: string
  description: string
}

const SCENARIOS: Scenario[] = [
  { key: 'payment_api_500', title: 'Payment API 500 errors', service: 'payment-api', severity: 'P1', source: 'Jira', description: 'ConnectionPoolExhausted · 34% error rate' },
  { key: 'auth_jwt_failure', title: 'Auth service 401 failures', service: 'auth-service', severity: 'P1', source: 'PagerDuty', description: 'JWT_SECRET missing after config push' },
  { key: 'order_service_oom', title: 'Order service OOM kill loop', service: 'order-service', severity: 'P2', source: 'Kubernetes', description: 'Pod memory limit exceeded' },
  { key: 'search_stale_index', title: 'Search returning no results', service: 'search-service', severity: 'P2', source: 'Zendesk', description: 'Stale shard replica after deploy' },
  { key: 'vpn_gateway_down', title: 'VPN gateway failure', service: 'vpn-gateway', severity: 'P1', source: 'ServiceNow', description: '200+ engineers locked out' },
  { key: 'billing_overcharge', title: 'Billing engine overcharging', service: 'billing-engine', severity: 'P1', source: 'ITSM', description: 'Rounding logic regression · 1,400 invoices' },
  { key: 'notification_backlog', title: 'Notification queue backlog', service: 'notification-service', severity: 'P2', source: 'manual', description: '2.3M messages queued · 45min+ delay' },
]

const SEV_COLOR = { P1: 'var(--danger)', P2: 'var(--warning)' }

export function DemoTriggerPanel() {
  const [isOpen, setIsOpen] = useState(false)
  const [triggeredKey, setTriggeredKey] = useState<string | null>(null)
  const [repoMode, setRepoMode] = useState(false)
  const [repoOwner, setRepoOwner] = useState('aumghelani')
  const [repoName, setRepoName] = useState('HiveOps-NatomaSub')
  const [repoFile, setRepoFile] = useState('README.md')
  const [repoDescription, setRepoDescription] = useState(
    'The README still mentions YHacks 2026 — remove all references.',
  )
  const [repoBusy, setRepoBusy] = useState(false)
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const handleTrigger = async (scenario: Scenario) => {
    setTriggeredKey(scenario.key)
    try {
      // Use the webhook endpoint directly with scenario-specific data
      const { data } = await axios.post('/api/incidents/webhook', {
        title: scenario.title,
        service: scenario.service,
        severity: scenario.severity,
        description: scenario.description,
        source: scenario.source,
      })
      queryClient.invalidateQueries({ queryKey: ['incidents'] })
      setIsOpen(false)
      setTriggeredKey(null)
      navigate(`/incident/${data.incident_id}`)
    } catch {
      // Fallback: use the default trigger
      try {
        const data = await api.incidents.triggerDemo()
        queryClient.invalidateQueries({ queryKey: ['incidents'] })
        setIsOpen(false)
        navigate(`/incident/${data.incident_id}`)
      } catch { /* backend down */ }
      setTriggeredKey(null)
    }
  }

  const handleRepoFix = async () => {
    if (repoBusy) return
    setRepoBusy(true)
    try {
      // 1. Create an incident so the pipeline runs and the dossier UI renders
      const webhook = await axios.post('/api/incidents/webhook', {
        title:       `Fix ${repoOwner}/${repoName}`,
        service:     `${repoOwner}/${repoName}`,
        severity:    'P2',
        description: repoDescription,
        source:      'GitHub',
      })
      const incidentId = webhook.data.incident_id

      // 2. Navigate so the user can watch the pipeline animate
      setIsOpen(false)
      navigate(`/incident/${incidentId}`)

      // 3. Wait ~9s for the agent pipeline to finish, then overwrite the
      //    dossier diff with a real LLM-generated patch against the repo.
      setTimeout(async () => {
        try {
          await api.repoFix.propose({
            owner:       repoOwner,
            repo:        repoName,
            description: repoDescription,
            incident_id: incidentId,
            files:       repoFile ? [repoFile] : undefined,
          })
          queryClient.invalidateQueries({ queryKey: ['evidence', incidentId] })
        } catch (e) {
          console.warn('repo-fix failed', e)
        }
      }, 9000)
    } catch (e) {
      console.warn('repo-fix trigger failed', e)
    } finally {
      setRepoBusy(false)
    }
  }

  const btnRef = useRef<HTMLDivElement>(null)
  const [panelPos, setPanelPos] = useState({ top: 0, right: 0 })

  const handleToggle = useCallback(() => {
    if (!isOpen && btnRef.current) {
      const rect = btnRef.current.getBoundingClientRect()
      setPanelPos({
        top: rect.bottom + 8,
        right: window.innerWidth - rect.right,
      })
    }
    setIsOpen(prev => !prev)
  }, [isOpen])

  return (
    <div ref={btnRef} style={{ position: 'relative' }}>
      <HiveButton variant="primary" size="sm" onClick={handleToggle}>
        Trigger Demo
      </HiveButton>

      <AnimatePresence>
        {isOpen && (
          <>
            <div style={{ position: 'fixed', inset: 0, zIndex: 49 }} onClick={() => setIsOpen(false)} />
            <motion.div
              initial={{ opacity: 0, y: -8, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -8, scale: 0.97 }}
              transition={{ duration: 0.2, ease: 'easeOut' }}
              style={{
                position: 'fixed',
                top: panelPos.top,
                right: Math.max(panelPos.right, 12),
                width: 400, maxWidth: 'calc(100vw - 24px)',
                maxHeight: `calc(100vh - ${panelPos.top + 16}px)`,
                background: 'var(--surface)', border: '1px solid var(--border)',
                borderRadius: 12, zIndex: 50,
                boxShadow: '0 16px 48px rgba(0,0,0,0.3)',
                display: 'flex', flexDirection: 'column',
              }}
            >
              <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontFamily: 'var(--font-mono)', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
                  {repoMode ? 'Fix a real GitHub repo' : 'Select demo scenario'}
                </span>
                <button
                  onClick={() => setRepoMode(m => !m)}
                  style={{
                    fontSize: 11, color: 'var(--amber)', background: 'none',
                    border: '1px solid var(--amber)', borderRadius: 4,
                    padding: '2px 8px', cursor: 'pointer',
                  }}
                >
                  {repoMode ? '← scenarios' : 'Fix a real repo →'}
                </button>
              </div>

              {repoMode && (
                <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <input
                      value={repoOwner}
                      onChange={e => setRepoOwner(e.target.value)}
                      placeholder="owner"
                      style={{ flex: 1, padding: '6px 10px', fontSize: 13, background: 'var(--elevated)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
                    />
                    <span style={{ alignSelf: 'center', color: 'var(--text-faint)' }}>/</span>
                    <input
                      value={repoName}
                      onChange={e => setRepoName(e.target.value)}
                      placeholder="repo"
                      style={{ flex: 1.4, padding: '6px 10px', fontSize: 13, background: 'var(--elevated)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
                    />
                  </div>
                  <input
                    value={repoFile}
                    onChange={e => setRepoFile(e.target.value)}
                    placeholder="path/to/file.py (optional)"
                    style={{ padding: '6px 10px', fontSize: 13, background: 'var(--elevated)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
                  />
                  <textarea
                    value={repoDescription}
                    onChange={e => setRepoDescription(e.target.value)}
                    placeholder="Describe the bug or fix needed"
                    rows={3}
                    style={{ padding: '6px 10px', fontSize: 13, background: 'var(--elevated)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text-primary)', resize: 'vertical', fontFamily: 'var(--font-body)' }}
                  />
                  <p style={{ fontSize: 11, color: 'var(--text-faint)', margin: 0, lineHeight: 1.4 }}>
                    HiveOps will read the file from GitHub via Natoma, ask Subconscious for a unified-diff patch,
                    and show it in the dossier with an Approve button.
                  </p>
                  <HiveButton variant="primary" size="md" onClick={handleRepoFix} disabled={repoBusy || !repoOwner || !repoName}>
                    {repoBusy ? 'Working…' : 'Propose patch'}
                  </HiveButton>
                </div>
              )}

              {!repoMode && (
              <div className="hive-scrollbar" style={{ flex: 1, overflowY: 'auto' }}>
                {SCENARIOS.map((s, i) => (
                  <motion.button
                    key={s.key}
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: i * 0.04 }}
                    onClick={() => handleTrigger(s)}
                    disabled={triggeredKey !== null}
                    style={{
                      width: '100%', padding: '12px 16px', background: 'transparent',
                      border: 'none', borderBottom: i < SCENARIOS.length - 1 ? '1px solid var(--border)' : 'none',
                      cursor: 'pointer', textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 4,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{
                        fontSize: 10, fontWeight: 700, color: SEV_COLOR[s.severity],
                        fontFamily: 'var(--font-mono)', background: `${SEV_COLOR[s.severity]}18`,
                        padding: '2px 6px', borderRadius: 4,
                      }}>{s.severity}</span>
                      <span style={{ fontSize: 13, color: 'var(--text-primary)', fontWeight: 500, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {s.title}
                      </span>
                      {triggeredKey === s.key && <HiveLoader size="sm" />}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ fontSize: 10, fontFamily: 'var(--font-mono)', color: 'var(--text-faint)', background: 'var(--elevated)', padding: '1px 6px', borderRadius: 4 }}>
                        {s.service}
                      </span>
                      <span style={{ fontSize: 10, color: 'var(--text-faint)', fontFamily: 'var(--font-mono)' }}>via {s.source}</span>
                      <span style={{ fontSize: 11, color: 'var(--text-faint)', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {s.description}
                      </span>
                    </div>
                  </motion.button>
                ))}
              </div>
              )}
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  )
}
