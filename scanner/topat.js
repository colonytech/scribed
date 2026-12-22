// usage: osascript -l JavaScript topat.js X Y
// Prints "WINDOW_NUMBER OWNER TITLE" of the topmost normal window at a screen point, or "none".
// The Cua Driver app keeps a see-through, click-through overlay over the whole screen for its pointer;
// it is not a window anyone can click into and is skipped.
ObjC.import('CoreGraphics');
function run(argv){
 var x=+argv[0], y=+argv[1];
 var l=ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly,0));
 var n=l.count;
 for(var i=0;i<n;i++){var w=l.objectAtIndex(i); var layer=w.objectForKey('kCGWindowLayer').js; if(layer!=0) continue;
  var owner=w.objectForKey('kCGWindowOwnerName').js;
  if(owner=='Cua Driver'||owner=='CuaDriver') continue;
  var b=w.objectForKey('kCGWindowBounds'); var X=b.objectForKey('X').js,Y=b.objectForKey('Y').js,W=b.objectForKey('Width').js,H=b.objectForKey('Height').js;
  if(x>=X&&x<X+W&&y>=Y&&y<Y+H){ var nm=w.objectForKey('kCGWindowName'); return w.objectForKey('kCGWindowNumber').js+' '+owner+' '+(nm?nm.js:'');}}
 return 'none';}
