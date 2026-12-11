import type {SceneLocale} from './boiler-scene-3d-copy'
import type {ScenePart} from './boiler-scene-inspector'

export const structureDefinitions=[
  {id:'casing',nodes:['CasingLeft','CasingRight','CasingRoof','CasingFront','CasingRear','FrontServiceDoor'],operation:'storage',cover:true,offset:[0,.4,2.4]},
  {id:'refractory',nodes:['Refractory'],operation:'storage',cover:true,offset:[0,0,-2]},
  {id:'upperDrum',nodes:['UpperDrum'],operation:'storage',offset:[0,2.3,0]},
  {id:'lowerDrum',nodes:['LowerDrum'],operation:'storage',offset:[0,-.3,1.8]},
  {id:'waterWalls',nodes:['WaterWallsLeft','WaterWallsRight'],operation:'storage',offset:[0,0,2]},
  {id:'convection',nodes:['ConvectionBank'],operation:'storage',offset:[2,0,0]},
  {id:'burner',nodes:['Burner'],operation:'burner',offset:[-2,0,0]},
  {id:'fuel',nodes:['FuelInlet'],operation:'burner',offset:[-1,0,1.8]},
  {id:'feedwater',nodes:['FeedwaterInlet'],offset:[0,1,-2]},
  {id:'steam',nodes:['SteamOutlet'],operation:'steam',offset:[1,2,0]},
  {id:'safety',nodes:['SafetyValves'],operation:'safety',offset:[0,2,-1.6]},
  {id:'instruments',nodes:['Instruments'],operation:'safety',offset:[-1.5,.5,1.8]},
  {id:'flue',nodes:['FlueOutlet'],offset:[2,1,0]},
  {id:'frame',nodes:['SupportFrame','Frame'],offset:[0,-.6,0]},
  {id:'access',nodes:['ServiceAccess','AccessPlatform'],offset:[0,0,2.4]},
  {id:'blowdown',nodes:['Blowdown'],offset:[1,-.5,1.8]},
  {id:'vessel',nodes:['PressureVessel'],operation:'storage',offset:[0,1.8,0]},
] as const satisfies readonly {id:string,nodes:readonly string[],operation?:ScenePart,cover?:boolean,offset:readonly number[]}[]

export type StructurePart=typeof structureDefinitions[number]['id']
export type AssemblyMode='assembled'|'cutaway'|'exploded'|'custom'
export function structureForName(name:string):StructurePart|undefined {
  return structureDefinitions.find(group=>group.nodes.some(node=>name===node||name.startsWith(`${node}_`)))?.id
}
export function structureOperation(part:StructurePart):ScenePart|undefined {
  const definition=structureDefinitions.find(group=>group.id===part)
  return definition&&'operation' in definition?definition.operation:undefined
}
export function explosionVector(value:unknown,fallback:readonly number[]):[number,number,number] {
  return Array.isArray(value)&&value.length===3&&value.every(number=>typeof number==='number'&&Number.isFinite(number))
    ?[value[0],value[1],value[2]]:[fallback[0]??0,fallback[1]??0,fallback[2]??0]
}

interface StructureText {
  readings:string;structure:string;view:string;assembled:string;cutaway:string;exploded:string;custom:string;
  separation:string;groups:string;show:string;focus:string;restore:string;hidden:string;reference:string;boundary:string;
  hint:string;selection:string;noGroups:string;disassembly:string;parts:Record<StructurePart,{name:string;description:string}>
}
export const structureCopy:Record<SceneLocale,StructureText>={
  zh:{
    readings:'运行读数',structure:'结构查看',view:'查看内容',assembled:'整机',cutaway:'去外壳',exploded:'爆炸图',custom:'自定义结构',
    separation:'拆解程度',groups:'部件与可见性',show:'显示',focus:'聚焦此部件',restore:'恢复整机',hidden:'此部件已隐藏；勾选显示后可聚焦。',
    reference:'ДКВр-10-13 · 结构参考模型',boundary:'依据公开资料制作的结构参考，非现场设备复刻；运行读数来自当前仿真。',
    hint:'点选部件查看说明，勾选控制显示；拆解仅改变视图。',selection:'选中部件',noGroups:'当前模型暂无可拆解部件。',disassembly:'示意拆解，不代表现场检修顺序。',
    parts:{
      casing:{name:'外壳面板',description:'外侧围护面板形成锅炉外形。去外壳视图同时隐藏外壳与炉衬，以查看内部受热面。'},
      refractory:{name:'耐火炉衬',description:'炉膛围护中的耐火层。模型以独立结构层表示，便于观察炉膛与受热面的空间关系。'},
      upperDrum:{name:'上锅筒',description:'位于上部的纵向锅筒，是汽水系统的汇集部件。结构模型不展示实际液位或内部汽水状态。'},
      lowerDrum:{name:'下锅筒',description:'位于后段下部的锅筒，与对流管束连接。锅筒位置用于说明双锅筒布置。'},
      waterWalls:{name:'炉膛水冷壁',description:'沿炉膛两侧布置的受热管。左右管屏作为独立组向两侧展开，展示炉膛空间。'},
      convection:{name:'对流管束',description:'后部连接上下锅筒的受热管束。管束用于表达对流受热面布置，不是逐根制造图。'},
      burner:{name:'燃烧器',description:'位于炉前的燃烧器组件。外形用于识别燃烧系统位置，不代表实际火焰或启停状态。'},
      fuel:{name:'燃气供给管路',description:'通向燃烧器的燃气管路结构。管路显示不代表阀位、入口压力或天然气流量已接入。'},
      feedwater:{name:'给水入口',description:'给水进入锅炉系统的连接位置。模型展示连接路径，不推断给水阀状态或实际流量。'},
      steam:{name:'蒸汽出口',description:'上部蒸汽引出连接。结构视图说明路径；运行页中的母管数据仍只对应原仿真记录。'},
      safety:{name:'安全阀组件',description:'上部安全泄放附件的结构位置。模型外观不表示安全阀正在开启或已通过现场校验。'},
      instruments:{name:'仪表与附件',description:'锅炉外侧仪表和连接附件的结构示意。表盘外观为模型细节，不是实时测量值。'},
      flue:{name:'烟气出口',description:'后部烟气引出连接，用于辨认燃烧侧的出口方向。当前视图不计算烟气流场。'},
      frame:{name:'支撑底架',description:'承托锅炉各部件的底架结构。底架尺寸和连接细节用于可视化，不用于土建或安装设计。'},
      access:{name:'检修平台与通道',description:'外侧平台、踏步及检修通道，用于展示人员接近设备的空间关系。'},
      blowdown:{name:'排污管路',description:'下部排污连接管路。此处仅展示部件位置，不表示排污操作正在执行。'},
      vessel:{name:'炉体',description:'现有示意模型的炉体分组，用于兼容原运行数据检查视图。'},
    },
  },
  en:{
    readings:'Operating readings',structure:'Structure',view:'View content',assembled:'Assembled',cutaway:'Remove casing',exploded:'Exploded',custom:'Custom structure',
    separation:'Separation',groups:'Parts and visibility',show:'Show',focus:'Focus on this part',restore:'Restore assembly',hidden:'This part is hidden. Show it before focusing.',
    reference:'DKVr-10-13 · structural reference',boundary:'Structural reference based on public sources, not a replica of site equipment. Readings belong to the current simulation.',
    hint:'Select a part for its description; check parts to show them. Disassembly changes the view only.',selection:'Selected part',noGroups:'This model has no available assembly groups.',disassembly:'Illustrative disassembly, not a maintenance sequence.',
    parts:{
      casing:{name:'Casing panels',description:'External enclosure panels define the boiler outline. The cutaway hides both casing and lining to reveal the heating surfaces.'},
      refractory:{name:'Refractory lining',description:'The furnace refractory layer is shown separately to clarify the relationship between the enclosure and heating surfaces.'},
      upperDrum:{name:'Upper drum',description:'The longitudinal upper drum forms a collection point in the water and steam system. No actual water level or internal fluid state is shown.'},
      lowerDrum:{name:'Lower drum',description:'The drum below the rear section connects to the convection bank. Its position illustrates the two-drum arrangement.'},
      waterWalls:{name:'Furnace water walls',description:'Heating tubes along the furnace sides. The left and right panels separate in opposite directions to expose the furnace space.'},
      convection:{name:'Convection tube bank',description:'Rear heating tubes connect the upper and lower drums. The bank illustrates the arrangement, rather than a tube-by-tube manufacturing drawing.'},
      burner:{name:'Burner assemblies',description:'Burner assemblies at the front of the furnace. Their appearance identifies the combustion system, without indicating flame or operating state.'},
      fuel:{name:'Gas supply piping',description:'Gas piping leading to the burners. Its appearance does not establish valve position, inlet pressure or measured natural gas flow.'},
      feedwater:{name:'Feedwater inlet',description:'The feedwater connection into the boiler system. The model shows its path without implying valve status or measured flow.'},
      steam:{name:'Steam outlet',description:'The upper steam takeoff connection. Header readings in the operating view still belong to the original simulation record.'},
      safety:{name:'Safety valve assemblies',description:'Structural location of the upper pressure-relief fittings. Their appearance does not indicate valve opening or site certification.'},
      instruments:{name:'Instruments and fittings',description:'External instruments and connected fittings. Dial appearances are model details, not live measurements.'},
      flue:{name:'Flue gas outlet',description:'The rear flue gas connection identifies the combustion-side outlet. This view does not compute flue gas flow.'},
      frame:{name:'Support frame',description:'The frame supports the assembly. Dimensions and connections are visual references, not civil or installation specifications.'},
      access:{name:'Service access',description:'Platforms, steps and external service access show how the surrounding spaces relate to the equipment.'},
      blowdown:{name:'Blowdown piping',description:'Lower blowdown connections. Showing these components does not indicate an active blowdown operation.'},
      vessel:{name:'Boiler body',description:'The existing illustrative body group preserves compatibility with the operating readings view.'},
    },
  },
  ru:{
    readings:'Рабочие значения',structure:'Конструкция',view:'Содержание вида',assembled:'В сборе',cutaway:'Снять обшивку',exploded:'Разнесённый вид',custom:'Настроенный вид',
    separation:'Степень разнесения',groups:'Узлы и видимость',show:'Показать',focus:'Показать узел крупно',restore:'Восстановить сборку',hidden:'Узел скрыт. Включите видимость перед фокусировкой.',
    reference:'ДКВр-10-13 · конструктивный образец',boundary:'Конструктивная модель по открытым источникам, не копия оборудования предприятия. Значения относятся к текущей симуляции.',
    hint:'Выберите узел для описания; флажки управляют видимостью. Разборка меняет только изображение.',selection:'Выбранный узел',noGroups:'В этой модели нет доступных групп для разборки.',disassembly:'Условная разборка, не последовательность ремонта.',
    parts:{
      casing:{name:'Панели обшивки',description:'Наружные панели формируют контур котла. Вид без обшивки скрывает также футеровку для осмотра поверхностей нагрева.'},
      refractory:{name:'Огнеупорная футеровка',description:'Огнеупорный слой топки показан отдельно, чтобы пояснить расположение ограждения и поверхностей нагрева.'},
      upperDrum:{name:'Верхний барабан',description:'Продольный верхний барабан объединяет водопаровую систему. Фактический уровень воды и состояние среды внутри не показываются.'},
      lowerDrum:{name:'Нижний барабан',description:'Барабан в нижней части заднего участка соединён с конвективным пучком. Положение иллюстрирует двухбарабанную компоновку.'},
      waterWalls:{name:'Экраны топки',description:'Нагревательные трубы вдоль боковых стен топки. Левый и правый экраны раздвигаются в разные стороны, открывая топочный объём.'},
      convection:{name:'Конвективный пучок',description:'Задний трубный пучок соединяет верхний и нижний барабаны. Показана компоновка, а не рабочий чертёж каждой трубы.'},
      burner:{name:'Горелочные устройства',description:'Горелки на фронте топки. Внешний вид показывает расположение системы сжигания, но не наличие пламени или рабочее состояние.'},
      fuel:{name:'Газовая обвязка',description:'Газовые трубопроводы к горелкам. Вид не определяет положение арматуры, давление на вводе или измеренный расход газа.'},
      feedwater:{name:'Ввод питательной воды',description:'Подключение питательной воды к котлу. Показан путь без утверждений о положении арматуры или фактическом расходе.'},
      steam:{name:'Выход пара',description:'Верхнее пароотводящее подключение. Значения коллектора в рабочем виде относятся к исходной записи моделирования.'},
      safety:{name:'Предохранительные клапаны',description:'Расположение верхней предохранительной арматуры. Внешний вид не означает открытие клапанов или проверку на предприятии.'},
      instruments:{name:'Приборы и арматура',description:'Внешние приборы и подключения. Шкалы являются деталями модели, а не текущими измерениями.'},
      flue:{name:'Выход дымовых газов',description:'Заднее подключение показывает направление выхода дымовых газов. Течение газов в этом виде не рассчитывается.'},
      frame:{name:'Опорная рама',description:'Рама поддерживает сборку. Размеры и соединения служат для визуализации, не для строительного или монтажного проекта.'},
      access:{name:'Площадки обслуживания',description:'Наружные площадки, ступени и проходы показывают доступ к оборудованию и расположение окружающего пространства.'},
      blowdown:{name:'Линии продувки',description:'Нижние продувочные подключения. Их отображение не означает выполнение продувки.'},
      vessel:{name:'Корпус котла',description:'Группа корпуса прежней условной модели сохраняет совместимость с просмотром рабочих значений.'},
    },
  },
}
