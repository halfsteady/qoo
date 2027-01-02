// Where a widget was that somebody has just taken away: it may not have been meant. `now` comes from the hub.
export const widget = { name: "Taken away", size: [340, 62] };

export default function Undone({ settings }) {
  const now = settings.now;
  if (!now) return null;
  return (
    <Row flex={1} pl={16} pr={8} gap={8} align="center" bg="#14161c" border="white/14" radius={18}>
      {!now.tap && <Icon name="trash-2" size={16} color="dim" />}
      <Col flex={1} gap={1}><Text lines={1} weight="medium">{now.name}</Text><Text size="sm" color="dim" lines={1}>Taken away. Kept for a week.</Text></Col>
      <Button size="sm" h={now.tap ? 44 : 32} kind="primary" icon="undo-2" onClick={() => hub({ op: "undo" })}>Undo</Button>
      <Button size="sm" h={now.tap ? 44 : 32} w={now.tap ? 44 : 32} kind="quiet" icon="x" tip="Leave it so" onClick={() => hub({ op: "closed" })} />
    </Row>
  );
}
