import React, { useMemo } from 'react';
import { buildStory } from '@/lib/sessionStory.js';

const RISK_TEXT = {
  Low: 'text-sig-ok',
  Medium: 'text-sig-human',
  High: 'text-sig-amber',
  Critical: 'text-sig-bot',
};

/** One-sentence story of the watched session: intent, risk and likely next move. */
export default function StoryLine({ session, milestones, events }) {
  const story = useMemo(() => {
    const mine = (Array.isArray(events) ? events : []).filter((e) => e && e.session_id === session?.id);
    const canaryHits = mine.filter((e) => e.type === 'CANARY_HIT').length;
    return buildStory({ session, milestones, events: mine, canaryHits });
  }, [session, milestones, events]);

  return (
    <p className="mt-1.5 text-[15px] leading-snug text-cloud-2" aria-label="Session story">
      <span className="font-semibold text-hi">{story.intent}.</span>{' '}
      <span className={`font-semibold ${RISK_TEXT[story.riskLabel] || 'text-cloud-2'}`}>
        Risk {story.risk} of 100 ({story.riskLabel}).
      </span>
      {story.next && <span> Likely next: {story.next}.</span>}
      {story.evidence.length > 0 && <span className="text-cloud-3"> Based on: {story.evidence.join(', ')}.</span>}
    </p>
  );
}
