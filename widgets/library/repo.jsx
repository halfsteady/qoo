export const widget = {
  name: "Repository",
  about: "A GitHub project: does it build, what changed last, what is open.",
  icon: "git-branch",
  kind: "Numbers",
  size: [340, 290],
  accent: "#a5b4fc",
  settings: { repo: { label: "Which (owner/name)", value: "lucide-icons/lucide" } },
  sample: {
    settings: { repo: "harbour/tide-clock" },
    fetch: (url) => (/runs/.test(url) ? { workflow_runs: [{ status: "completed", conclusion: "success", name: "Tests", updated_at: new Date(Date.now() - 12e5).toISOString() }] }
      : /commits/.test(url) ? [["Draw the moon where it is, and not where it was", "Mia", 20], ["Faster start: read the tide table once", "Theo", 190], ["Say what is wrong when there is no sensor", "Ada", 1500]].map(([message, name, ago], i) => ({ sha: "s" + i, html_url: "x", commit: { message, author: { name, date: new Date(Date.now() - ago * 60000).toISOString() } } }))
      : { full_name: "harbour/tide-clock", stargazers_count: 1284, open_issues_count: 17, forks_count: 63, html_url: "x" }),
  },
};

export default function Repo({ settings }) {
  const name = settings.repo.trim().replace(/^https?:\/\/github\.com\//, "").replace(/\/$/, ""), base = /^[\w.-]+\/[\w.-]+$/.test(name) ? `https://api.github.com/repos/${name}` : null;
  const { data: r, error } = useFetch(base, { every: 1200 });
  const { data: runs } = useFetch(base && base + "/actions/runs?per_page=1", { every: 900 });
  const { data: commits } = useFetch(base && base + "/commits?per_page=6", { every: 900 });
  useNow("minute");
  const run = runs?.workflow_runs?.[0];
  const [icon, color, words] = !run ? ["circle-dashed", "faint", "No checks"] : run.status !== "completed" ? ["loader", "warn", "Running"] : run.conclusion === "success" ? ["circle-check", "good", "Passing"] : run.conclusion === "failure" ? ["circle-x", "bad", "Failing"] : ["circle-slash", "dim", run.conclusion ?? "?"];
  if (!base || (error && !r)) return <Col p={18} gap={8}><Icon name="git-branch" color="accent" /><Text weight="semibold">{base ? name : "Which repository?"}</Text><Text color="dim">{base ? "GitHub does not show that one" : "Set it in the settings, as owner/name"}</Text></Col>;
  const Count = ({ icon, n, tip }) => <Row gap={5} align="center" tip={tip}><Icon name={icon} size={14} color="dim" /><Text size="sm" color="dim" tabular>{n === undefined ? "–" : n >= 10000 ? format.number(n / 1000, 1) + "k" : format.number(n)}</Text></Row>;
  return (
    <Col p={18} pb={10} gap={12}>
      <Row gap={9} align="center">
        <Icon name="git-branch" size={18} color="accent" />
        <Text weight="semibold" flex={1} lines={1} onClick={r && (() => open(r.html_url))}>{name.split("/")[0]}<Text color="faint"> / </Text>{name.split("/")[1]}</Text>
      </Row>
      <Row wrap gap={14} gapY={6} align="center">
        <Row h={26} px={10} gap={6} radius={13} bg={color + "/16"} align="center" flex={0} tip={run?.name} onClick={run?.html_url && (() => open(run.html_url))}><Icon name={icon} size={14} color={color} /><Text size="sm" weight="medium" color={color}>{words}</Text></Row>
        <Spacer />
        <Row wrap gap={14} align="center">
          <Count icon="star" n={r?.stargazers_count} tip="Stars" /><Count icon="circle-dot" n={r?.open_issues_count} tip="Open issues and pull requests" /><Count icon="git-fork" n={r?.forks_count} tip="Forks" />
        </Row>
      </Row>
      <Divider />
      <Scroll flex={1} gap={2}>
        {(Array.isArray(commits) ? commits : []).map((c) => (
          <Col key={c.sha} px={8} py={6} mx={-8} radius={9} gap={1} onClick={() => open(c.html_url)}>
            <Text size={13.5} weight="medium" lines={1}>{c.commit.message.split("\n")[0]}</Text>
            <Text size="xs" color="dim" lines={1}>{c.commit.author.name}, {format.ago(c.commit.author.date)}</Text>
          </Col>
        ))}
      </Scroll>
    </Col>
  );
}
