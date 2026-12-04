export function splitAgents<T>(items: T[], kind: (item: T) => string) {
  return [
    { title: 'Model agents', noModel: false, items: items.filter((item) => kind(item) === 'real') },
    { title: 'Reference and simulated agents', noModel: true, items: items.filter((item) => kind(item) !== 'real') },
  ].filter((group) => group.items.length > 0)
}
