const settingsViews = {}
let activeNodes = []
function bindNetwork(nodes) {
  activeNodes = nodes
}
export { activeNodes, bindNetwork, settingsViews }
