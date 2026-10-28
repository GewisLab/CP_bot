"""Editable polylines in the imported drawing's 1000 x 600 coordinate frame."""
import copy
import math

from .poetry import validate_scene,_segment_hits_rect
from .poetry_trace import simplify


def points(path):return [command[-2:] for command in path['commands']]


def distance_to_segment(point,a,b):
    dx,dy=b[0]-a[0],b[1]-a[1];length=dx*dx+dy*dy
    ratio=max(0.,min(1.,((point[0]-a[0])*dx+(point[1]-a[1])*dy)/length)) if length else 0.
    return math.dist(point,[a[0]+ratio*dx,a[1]+ratio*dy])


class LineEditor:
    def __init__(self,scene):
        validate_scene(scene,scene['poem'])
        self.initial=copy.deepcopy(scene);self.scene=copy.deepcopy(scene)
        self.selection=set();self.undo_stack=[];self.redo_stack=[]

    @property
    def edited(self):return self.scene!=self.initial

    def commit(self,scene,selection=None):
        if scene['paths']:validate_scene(scene,scene['poem'])
        if scene==self.scene:
            if selection is not None:self.selection=set(selection)
            return False
        self.undo_stack.append((copy.deepcopy(self.scene),set(self.selection)))
        self.undo_stack=self.undo_stack[-50:];self.redo_stack.clear()
        self.scene=copy.deepcopy(scene)
        self.selection=set(selection or ())
        return True

    def undo(self):
        if not self.undo_stack:return False
        self.redo_stack.append((copy.deepcopy(self.scene),set(self.selection)))
        self.scene,self.selection=self.undo_stack.pop();return True

    def redo(self):
        if not self.redo_stack:return False
        self.undo_stack.append((copy.deepcopy(self.scene),set(self.selection)))
        self.scene,self.selection=self.redo_stack.pop();return True

    def hit(self,point,tolerance):
        best=None;distance=tolerance
        for index,path in enumerate(self.scene['paths']):
            vertices=points(path)
            for a,b in zip(vertices,vertices[1:]):
                candidate=distance_to_segment(point,a,b)
                if candidate<=distance:best=index;distance=candidate
        return best

    def node(self,point,tolerance):
        best=None;distance=tolerance
        for index in sorted(self.selection):
            for vertex,value in enumerate(points(self.scene['paths'][index])):
                candidate=math.dist(point,value)
                if candidate<=distance:best=(index,vertex);distance=candidate
        return best

    def select_box(self,rect,additive=False):
        x0,x1=sorted((rect[0],rect[2]));y0,y1=sorted((rect[1],rect[3]))
        found={index for index,path in enumerate(self.scene['paths']) if any(
            _segment_hits_rect(a,b,[x0,y0,x1,y1]) for a,b in zip(points(path),points(path)[1:]))}
        self.selection=(self.selection|found) if additive else found
        return set(self.selection)

    def translated(self,source,selection,dx,dy):
        result=copy.deepcopy(source)
        cloud=[point for index in selection for point in points(source['paths'][index])]
        if not cloud:return result
        dx=min(max(dx,-min(p[0] for p in cloud)),1000-max(p[0] for p in cloud))
        dy=min(max(dy,-min(p[1] for p in cloud)),600-max(p[1] for p in cloud))
        for index in selection:
            for command in result['paths'][index]['commands']:
                command[1]=round(command[1]+dx,6);command[2]=round(command[2]+dy,6)
        return result

    def moved_node(self,source,node,point):
        result=copy.deepcopy(source);index,vertex=node
        result['paths'][index]['commands'][vertex][1:]=[round(min(1000,max(0,point[0])),6),round(min(600,max(0,point[1])),6)]
        return result

    def add(self,vertices):
        clean=[]
        for x,y in vertices:
            point=[round(min(1000,max(0,x)),6),round(min(600,max(0,y)),6)]
            if not clean or math.dist(point,clean[-1])>1e-6:clean.append(point)
        if len(clean)<2:return False
        clean=simplify(clean,.8);scene=copy.deepcopy(self.scene);added=[]
        for start in range(0,len(clean)-1,199):
            part=clean[start:start+200];added.append(len(scene['paths']))
            scene['paths'].append({'label':f'手绘线条/{len(scene["paths"])+1}',
                                   'commands':[['M',*part[0]],*[['L',*point] for point in part[1:]]]})
        return self.commit(scene,added)

    def delete(self):
        if not self.selection:return False
        scene=copy.deepcopy(self.scene)
        scene['paths']=[path for index,path in enumerate(scene['paths']) if index not in self.selection]
        return self.commit(scene)
