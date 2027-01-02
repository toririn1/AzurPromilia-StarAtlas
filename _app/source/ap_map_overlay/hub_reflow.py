"""Width-aware common hub controls; Qt logical geometry only."""
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtWidgets import QLayout, QSizePolicy, QWidget, QScrollArea, QFrame


class WrapLayout(QLayout):
    """Lay out real styled item hints, wrapping whole controls, never eliding."""
    def __init__(self, parent=None, *, spacing=6, right=False):
        super().__init__(parent)
        self._items=[]
        self._right=right
        self.vertical=False
        self.setContentsMargins(0,0,0,0)
        self.setSpacing(spacing)

    def addItem(self,item):
        self._items.append(item)
        self.invalidate()

    def count(self):return len(self._items)
    def itemAt(self,index):return self._items[index] if 0<=index<len(self._items) else None
    def takeAt(self,index):
        if 0<=index<len(self._items):
            item=self._items.pop(index)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):return Qt.Orientation(0)
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self._arrange(QRect(0,0,max(1,width),0),False)
    def _shown(self):
        return [item for item in self._items if item.widget() is None or not item.widget().isHidden()]
    def minimumSize(self):
        result=QSize(0,0)
        for item in self._shown():result=result.expandedTo(item.minimumSize())
        m=self.contentsMargins()
        return result+QSize(m.left()+m.right(),m.top()+m.bottom())
    def columnWidth(self):
        m=self.contentsMargins()
        return max((max(i.sizeHint().width(),i.minimumSize().width()) for i in self._shown()),default=0)+m.left()+m.right()
    def sizeHint(self):
        items=self._shown();m=self.contentsMargins()
        if self.vertical:
            return QSize(self.columnWidth(),sum(i.sizeHint().height() for i in items)+max(0,len(items)-1)*self.spacing()+m.top()+m.bottom())
        return QSize(sum(max(i.sizeHint().width(),i.minimumSize().width()) for i in items)+max(0,len(items)-1)*self.spacing()+m.left()+m.right(),
                     max((i.sizeHint().height() for i in items),default=0)+m.top()+m.bottom())

    def setGeometry(self,rect):
        super().setGeometry(rect)
        self._arrange(rect,True)

    def _arrange(self,rect,apply):
        m=self.contentsMargins()
        area=rect.adjusted(m.left(),m.top(),-m.right(),-m.bottom())
        width=max(1,area.width());gap=self.spacing()
        rows=[];row=[];used=0
        for item in self._shown():
            hint=item.sizeHint().expandedTo(item.minimumSize())
            w=max(item.minimumSize().width(),width if self.vertical else min(width,hint.width()))
            if row and (self.vertical or used+gap+w>width):
                rows.append(row);row=[];used=0
            used+=w+(gap if row else 0)
            row.append((item,w,hint.height()))
        if row:rows.append(row)
        y=area.y()
        for row in rows:
            total=sum(w for _,w,_ in row)+gap*(len(row)-1)
            heights=[max(h,item.heightForWidth(w)) if item.hasHeightForWidth() else h for item,w,h in row]
            height=max(heights,default=0)
            x=area.x()+max(0,width-total) if self._right else area.x()
            for (item,w,_),h in zip(row,heights):
                if apply:item.setGeometry(QRect(x,y+(height-h)//2,w,h))
                x+=w+gap
            y+=height+gap
        return m.top()+m.bottom()+max(0,y-area.y()-(gap if rows else 0))


def wrap_widget(parent=None,*,spacing=6,right=False):
    w=QWidget(parent)
    layout=WrapLayout(w,spacing=spacing,right=right)
    policy=QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
    policy.setHeightForWidth(True)
    w.setSizePolicy(policy)
    return w,layout


def vertical_scroll(content,name):
    """Common controls remain reachable even if the work area is short."""
    scroll=QScrollArea()
    scroll.setObjectName(name)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    content.setObjectName(name+"Content")
    scroll.viewport().setObjectName(name+"Viewport")
    scroll.setWidget(content)
    scroll.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    scroll.setMinimumSize(0,0)
    return scroll
