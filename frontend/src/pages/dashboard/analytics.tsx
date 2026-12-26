import { useMemo, useState } from 'react';
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import DashboardLayout from '../../components/DashboardLayout';
import { EmptyState, Loaded, PageHeader, Skeleton, Stat, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';
import { sourceName } from '../../lib/sourceName';

interface Daily {
  date: string;
  chatbot_id: string | null;
  sessions_count: number;
  messages_count: number;
  total_tokens: number;
  feedback_positive: number;
  feedback_negative: number;
}

interface SourceStats {
  source_id: string;
  retrieval_count: number;
  sync_success_count: number;
  sync_failure_count: number;
}

type Point = Record<string, string | number>;
interface Series {
  key: string;
  name: string;
  color: string;
  bar?: boolean;
}

const RANGES = [7, 30, 90];
// Each has a contrast of at least 3 to 1 on the light and on the dark card.
const COLORS = ['#2f7de1', '#0f9268', '#b87503', '#8b5cf6', '#e04848', '#0b8fab'];

const isoDate = (day: Date) => day.toISOString().slice(0, 10);
const shortDay = (day: string) => new Date(`${day}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

export default function DashboardAnalytics() {
  const [days, setDays] = useState(30);
  const load = useLoad(async () => {
    const start = new Date();
    start.setDate(start.getDate() - days);
    const [me, chatbots, sources, stats, daily] = await Promise.all([
      api.get<{ role: string }>('/auth/me'),
      api.getAll<{ id: string; name: string }>('/chatbots'),
      api.getAll<{ id: string; source_type: string; uri: string }>('/knowledge-sources'),
      api.get<SourceStats[]>('/analytics/sources'),
      api.get<Daily[]>(`/analytics/organization/daily?start_date=${isoDate(start)}&end_date=${isoDate(new Date())}`),
    ]);
    return { isAdmin: ['admin', 'platform_admin'].includes(me.role), chatbots, sources, daily, stats: new Map(stats.map((s) => [s.source_id, s])) };
  }, [days], 30_000);

  return (
    <DashboardLayout>
      <PageHeader title="Analytics">
        <div role="group" aria-label="Period" className="flex rounded-lg border bg-white p-1">
          {RANGES.map((range) => (
            <button
              key={range}
              type="button"
              aria-pressed={days === range}
              onClick={() => setDays(range)}
              className="rounded-md px-3 py-1.5 text-sm font-medium text-gray-600 aria-pressed:bg-amber-700 aria-pressed:text-white"
            >
              Last {range} days
            </button>
          ))}
        </div>
      </PageHeader>
      <Loaded load={load} skeleton={<Skeleton rows={3} height="h-64" />}>
        {({ daily, chatbots, sources, stats, isAdmin }) => (
          <>
            <Totals daily={daily} />
            <Activity daily={daily} />
            {chatbots.length > 1 && <Tokens daily={daily} chatbots={chatbots} />}
            {isAdmin && (
              <section className="card overflow-hidden">
                <h2 className="section-title p-6 pb-4">Knowledge source usage</h2>
                {sources.length === 0 ? (
                  <EmptyState title="No knowledge sources yet" />
                ) : (
                  <Table label="Knowledge source usage" head={['Source', 'Type', 'Used in answers', 'Synced', 'Sync failed']}>
                    {sources.map((source) => {
                      const row = stats.get(source.id);
                      return (
                        <tr key={source.id}>
                          <td className="max-w-xs break-words text-gray-900">{sourceName(source)}</td>
                          <td>{source.source_type}</td>
                          <td>{row?.retrieval_count ?? 0}</td>
                          <td>{row?.sync_success_count ?? 0}</td>
                          <td>{row?.sync_failure_count ?? 0}</td>
                        </tr>
                      );
                    })}
                  </Table>
                )}
              </section>
            )}
          </>
        )}
      </Loaded>
    </DashboardLayout>
  );
}

function Totals({ daily }: { daily: Daily[] }) {
  const sum = (key: 'messages_count' | 'sessions_count' | 'total_tokens' | 'feedback_positive' | 'feedback_negative') =>
    daily.reduce((total, row) => total + row[key], 0);
  return (
    <div className="mb-6 grid grid-cols-2 gap-4 md:grid-cols-4">
      <Stat label="Messages" value={sum('messages_count')} />
      <Stat label="Sessions" value={sum('sessions_count')} />
      <Stat label="Tokens" value={sum('total_tokens')} />
      <Stat label="Feedback" value={`${sum('feedback_positive')} good, ${sum('feedback_negative')} bad`} />
    </div>
  );
}

/** One point for each day, with `add` putting the numbers of a row into it. */
function byDay(daily: Daily[], add: (point: Point, row: Daily) => void): Point[] {
  const points = new Map<string, Point>();
  for (const row of [...daily].sort((a, b) => a.date.localeCompare(b.date))) {
    if (!points.has(row.date)) points.set(row.date, { day: shortDay(row.date) });
    add(points.get(row.date)!, row);
  }
  return [...points.values()];
}

const plus = (point: Point, key: string, amount: number) => {
  point[key] = Number(point[key] ?? 0) + amount;
};

function Activity({ daily }: { daily: Daily[] }) {
  const points = useMemo(
    () => byDay(daily, (point, row) => {
      plus(point, 'messages', row.messages_count);
      plus(point, 'sessions', row.sessions_count);
    }),
    [daily],
  );
  return (
    <Chart
      title="Messages and sessions per day"
      points={points}
      series={[
        { key: 'messages', name: 'Messages', color: COLORS[0], bar: true },
        { key: 'sessions', name: 'Sessions', color: COLORS[1] },
      ]}
    />
  );
}

function Tokens({ daily, chatbots }: { daily: Daily[]; chatbots: { id: string; name: string }[] }) {
  const points = useMemo(
    () => byDay(daily, (point, row) => {
      if (row.chatbot_id) plus(point, row.chatbot_id, row.total_tokens);
    }),
    [daily],
  );
  return (
    <Chart
      title="Tokens per day by chatbot"
      points={points}
      series={chatbots.map((bot, i) => ({ key: bot.id, name: bot.name, color: COLORS[i % COLORS.length] }))}
    />
  );
}

/** The chart, and the same numbers as a table for whoever cannot use a chart. */
function Chart({ title, points, series }: { title: string; points: Point[]; series: Series[] }) {
  const axis = { fontSize: 12, fill: 'rgb(var(--text-gray-600))' };
  return (
    <section aria-label={title} className="card mb-6 p-6">
      <h2 className="section-title mb-4">{title}</h2>
      {points.length === 0 ? (
        <EmptyState title="Nothing recorded in this period" />
      ) : (
        <>
          <div aria-hidden="true">
            <ResponsiveContainer width="100%" height={280}>
              <ComposedChart data={points} accessibilityLayer={false} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line-gray-200))" />
                <XAxis dataKey="day" tick={axis} />
                <YAxis tick={axis} />
                <Tooltip contentStyle={{ background: 'rgb(var(--surface))', borderColor: 'rgb(var(--line-gray-300))' }} />
                <Legend formatter={(name) => <span className="text-gray-700">{name}</span>} />
                {series.map(({ key, name, color, bar }) =>
                  bar ? (
                    <Bar key={key} dataKey={key} name={name} fill={color} radius={[3, 3, 0, 0]} isAnimationActive={false} />
                  ) : (
                    // The dots matter: a single day has no line.
                    <Line key={key} type="monotone" dataKey={key} name={name} stroke={color} strokeWidth={2} dot={{ r: 2 }} isAnimationActive={false} />
                  ),
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <details className="mt-4 text-sm">
            <summary className="link cursor-pointer">Show as a table</summary>
            <Table label={`${title}, as a table`} head={['Day', ...series.map(({ name }) => name)]}>
              {points.map((point) => (
                <tr key={point.day}>
                  <td>{point.day}</td>
                  {series.map(({ key }) => <td key={key}>{Number(point[key] ?? 0).toLocaleString()}</td>)}
                </tr>
              ))}
            </Table>
          </details>
        </>
      )}
    </section>
  );
}
