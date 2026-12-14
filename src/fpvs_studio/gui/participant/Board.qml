import QtQuick
import "." as Participant

Item {
    id: board
    property var scene: ({w: 960, h: 600, background: "#122333", items: []})
    property var drag: ({})
    property string inspected: ""
    property string limitMessage: ""
    Participant.Screen {
        designing: true
        inspected: board.inspected
        width: board.scene.w
        height: board.scene.h
        transformOrigin: Item.TopLeft
        transform: Scale { xScale: board.width / board.scene.w; yScale: board.height / board.scene.h }
        color: board.scene.background
        elements: board.scene.items
        limitMessage: board.limitMessage
        form: ({state: {open: true, ready: true}})
        drag: board.drag
    }
}
