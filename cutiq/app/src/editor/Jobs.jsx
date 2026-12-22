import { useState } from 'react'
import { ListChecks, X } from 'lucide-react'
import { call, clock, useStore } from '../core'
import { Bar, Btn, Icon } from '../ui'

export function Jobs({ floating }) {
  const jobs = useStore(s => s.jobs), [open, setOpen] = useState(false)
  const L = Object.values(jobs).sort((a, b) => b.at - a.at), live = L.filter(j => ['queued', 'running'].includes(j.state))
  if (!L.length) return null
  const p = live.length ? live.reduce((a, j) => a + j.progress, 0) / live.length : 1
  return (
    <div style={floating ? { position: 'fixed', right: 14, top: 10, zIndex: 41 } : null}>
      <Btn small kind="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{live.length ? <span className="row"><span className="spin" />{live.length === 1 ? live[0].label.slice(0, 34) : `${live.length} tasks`} {Math.round(p * 100)}%</span> : <span className="row"><ListChecks size={14} />Tasks</span>}</Btn>
      {open && <div className="jobs">{L.slice(0, 30).map(j => <div className="job" key={j.id}>
        <div className="row"><span className="grow ell">{j.label}</span>{['queued', 'running'].includes(j.state) && <Icon icon={X} size={13} label={`Cancel ${j.label}`} onClick={() => call('jobs.cancel', { id: j.id })} />}</div>
        {j.state === 'running' && <Bar v={j.progress} />}
        <small className={j.state === 'failed' ? 'bad sel' : ''}>{{ queued: 'Waiting', done: 'Done', cancelled: 'Cancelled', failed: j.error }[j.state] || [j.message, `${Math.round(j.progress * 100)}%`, j.extra?.eta != null && `${clock(j.extra.eta)} left`, j.extra?.fps && `${Math.round(j.extra.fps)} fps`].filter(Boolean).join(', ')}</small>
      </div>)}</div>}
    </div>
  )
}
