'use strict';

const MAX_DEPTH = 100;

function assertAstDepth(ast) {
  const pending = [{ node: ast, depth: 0, exit: false }];
  const active = new WeakSet();
  while (pending.length) {
    const { node, depth, exit } = pending.pop();
    if (!node || typeof node !== 'object') continue;
    if (exit) {
      active.delete(node);
      continue;
    }
    if (depth > MAX_DEPTH) throw new SyntaxError('braces: maximum nesting depth exceeded');
    if (active.has(node)) throw new SyntaxError('braces: cyclic AST');
    active.add(node);
    pending.push({ node, depth, exit: true });
    const parents = new WeakSet();
    let parent = node;
    let parentDepth = 0;
    while (parent && typeof parent === 'object') {
      if (parents.has(parent)) throw new SyntaxError('braces: cyclic parent chain');
      if (parentDepth > MAX_DEPTH + 1) throw new SyntaxError('braces: maximum parent depth exceeded');
      parents.add(parent);
      parent = parent.parent;
      parentDepth++;
    }
    if (Array.isArray(node.nodes)) {
      for (let i = node.nodes.length - 1; i >= 0; i--) {
        const child = node.nodes[i];
        pending.push({ node: child, depth: child && Array.isArray(child.nodes) ? depth + 1 : depth, exit: false });
      }
    }
  }
}

module.exports = { MAX_DEPTH, assertAstDepth };
