import { useEffect } from 'react'
import { Captions, Download, Film, Music, Plus, Redo2, Save, Sparkles, Type, Undo2, Wand2, Blend } from 'lucide-react'
import { cx, op, seqLen, set, useStore, useSeq, clock } from '../core'
import * as C from '../commands'
import { Btn, Empty, Icon, Select, Text, ask, confirm, menu, useSize } from '../ui'
import Viewer from './Viewer'
import Timeline from './Timeline'
import Left from './Left'
import Right from './Right'
import Mixer from './Mixer'
import { Jobs } from './Jobs'
import { openExport } from './open'

const RAIL = [['media', 'Media', Film], ['titles', 'Titles', Type], ['captions', 'Captions', Captions], ['effects', 'Effects', Wand2], ['transitions', 'Transitions', Blend], ['music', 'Music', Music], ['ai', 'AI tools', Sparkles]]
export default function Editor() {
  const { project, info, left, bottom } = useStore(), s = useSeq()
  const [lw, lg] = useSize('left', 330, 230, 620), [rw, rg] = useSize('right', 350, 270, 620), [th, tg] = useSize('timeline', 300, 130, 700)
  useEffect(() => { requestAnimationFrame(C.fit) }, [project?.active])
  if (!project) return <Empty title="No project is open"><Btn onClick={() => set({ page: 'home' })}>Go to your projects</Btn></Empty>
  const more = e => menu(e, [
    ['New timeline…', C.newSequence], ['Duplicate this timeline', () => op({ op: 'duplicate_sequence', seq: s.id }, 'Duplicate timeline')], ['Rename this timeline…', async () => { const name = await ask('Rename timeline', s.name); if (name) op({ op: 'update_sequence', patch: { name } }, 'Rename timeline') }],
    ['Delete this timeline', async () => { if (await confirm('Delete this timeline?', `“${s.name}” is removed. You can undo this.`, 'Delete', true)) op({ op: 'remove_sequence', seq: s.id }, 'Delete timeline') }, { danger: true, disabled: project.order.length < 2 }]])
  return (
    <div className="editor">
      <header className="top">
        <div className="name"><Text label="Project name" value={project.name} onCommit={name => op({ op: 'set_project', name }, 'Rename project')} style={{ borderColor: 'transparent', background: 'none', fontWeight: 600 }} /></div>
        <span className="vsep" />
        <div style={{ width: 210 }}><Select label="Timeline" value={project.active} onChange={seq => op({ op: 'activate', seq }, 'Switch timeline')} options={project.order.map(i => [i, `${project.sequences[i].name} (${clock(seqLen(project.sequences[i]) / project.sequences[i].fps)})`])} /></div>
        <Icon icon={Plus} label="Timeline options" onClick={more} />
        <span className="vsep" />
        <Icon icon={Undo2} label={info.can_undo ? `Undo ${info.can_undo}` : 'Nothing to undo'} disabled={!info.can_undo} onClick={C.undo} />
        <Icon icon={Redo2} label={info.can_redo ? `Redo ${info.can_redo}` : 'Nothing to redo'} disabled={!info.can_redo} onClick={C.redo} />
        <Icon icon={Save} label={info.saved ? 'Saved' : 'Save now'} on={!info.saved} onClick={C.save} />
        <span className="grow" />
        <Jobs />
        <Btn kind="primary" icon={Download} disabled={!seqLen(s)} onClick={openExport}>Export</Btn>
      </header>
      <div className="work" style={{ gridTemplateRows: `minmax(0,1fr) 5px ${th}px` }}>
        <div className="upper" style={{ gridTemplateColumns: `${lw}px 5px minmax(200px,1fr) 5px ${rw}px` }}>
          <div className="pane left" style={{ display: 'grid' }}>
            <div className="rail" role="tablist" aria-label="Tools">{RAIL.map(([id, l, I]) => <button type="button" role="tab" key={id} aria-selected={left === id} className={cx(left === id && 'on')} onClick={() => set({ left: id })}><I size={18} strokeWidth={1.7} />{l}</button>)}</div>
            <Left tab={left} />
          </div>
          <div {...lg('x', 1)} />
          <Viewer />
          <div {...rg('x', -1)} />
          <Right />
        </div>
        <div {...tg('y', -1)} />
        {bottom === 'mixer' ? <Mixer /> : <Timeline />}
      </div>
    </div>
  )
}
