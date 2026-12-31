const priority = { debug: 0, info: 1, warning: 2, error: 3 };
export function matches(line, query, level, component) {
    return (level === 'all' || priority[line.level] >= priority[level.toLowerCase()]) && (component === 'all' || line.text.includes(component.toLowerCase())) && line.text.includes(query.toLowerCase().trim());
}
