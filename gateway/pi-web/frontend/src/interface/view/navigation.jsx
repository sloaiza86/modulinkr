import { Combobox as ComboboxPrimitive } from '@base-ui/react/combobox'
import { ChevronLeft as ChevronLeftIcon, ChevronRight as ChevronRightIcon } from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import modbusConsoleText from '@/locales/modbus-console.catalog'
import { rawActive } from '@/lib/modbus-raw'
import interfaceCopy from '@/locales/interface.catalog'
import { NotificationStatus } from '../notifications'
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useInbox } from '../inbox'
import { activeLocale as viewerLocale } from '@/lib/locale'
import { directory as settingsDirectory } from '../settings/directory'
import settingsCopy from '@/review/admin-copy.catalog'
import { useOperationAccess } from '@/hooks/use-operation-access'
import { Action43 } from '../settings/Shared43.jsx'
import { useSettingsPage } from '../session'
import * as React from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { Anchor } from './navigation-state.js'
import {
  CardDescription,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
  WorkspaceInput,
} from './controls.jsx'
import { settingsLabels } from './formatting.js'
import {
  WorkspaceAlertDialog,
  WorkspaceAlertDialogAction,
  WorkspaceAlertDialogCancel,
  WorkspaceAlertDialogContent,
  WorkspaceAlertDialogDescription,
  WorkspaceAlertDialogFooter,
  WorkspaceAlertDialogHeader,
  WorkspaceAlertDialogTitle,
  WorkspaceAlertDialogTrigger,
  WorkspaceItemGroup,
} from './feedback.jsx'
import {
  WorkspaceCollapsible,
  WorkspaceCollapsibleContent,
  WorkspaceCollapsibleTrigger,
} from './activity.jsx'
import {
  WorkspaceBadge,
  WorkspaceTabs,
  WorkspaceTabsContent,
  WorkspaceTabsList,
  WorkspaceTabsTrigger,
} from './forms.jsx'
import { PositionedTabList, Sheet } from './settings-tools.jsx'
import { PickerField, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from './overlays.jsx'
import { RawFrame } from './write-history.jsx'
import {
  nodeLocationLabels,
  settingsRoutes,
  workspaceLabels,
  geoLabels,
  names44,
  navigationItems,
} from './labels.js'
import {
  formatMapReading,
  iconData,
  nodeTypeIndex,
  notificationTime,
  artwork,
  nodeTitle,
  locationItem,
} from './protocols.js'
import { ServiceIcon } from './overview.jsx'
import { WorkspaceContext } from './context.js'
const Button = WorkspaceButton
const Card = WorkspaceCard
const CardTitle = WorkspaceCardTitle
const CardHeader = WorkspaceCardHeader
const CardContent = WorkspaceCardContent
const Badge = WorkspaceBadge
const Input = WorkspaceInput
const glyphs36 = {
  X: [
    [
      'path',
      {
        d: 'M18 6 6 18',
        key: '1bl5f8',
      },
    ],
    [
      'path',
      {
        d: 'm6 6 12 12',
        key: 'd8bk6v',
      },
    ],
  ],
  Cpu: [
    [
      'path',
      {
        d: 'M12 20v2',
        key: '1lh1kg',
      },
    ],
    [
      'path',
      {
        d: 'M12 2v2',
        key: 'tus03m',
      },
    ],
    [
      'path',
      {
        d: 'M17 20v2',
        key: '1rnc9c',
      },
    ],
    [
      'path',
      {
        d: 'M17 2v2',
        key: '11trls',
      },
    ],
    [
      'path',
      {
        d: 'M2 12h2',
        key: '1t8f8n',
      },
    ],
    [
      'path',
      {
        d: 'M2 17h2',
        key: '7oei6x',
      },
    ],
    [
      'path',
      {
        d: 'M2 7h2',
        key: 'asdhe0',
      },
    ],
    [
      'path',
      {
        d: 'M20 12h2',
        key: '1q8mjw',
      },
    ],
    [
      'path',
      {
        d: 'M20 17h2',
        key: '1fpfkl',
      },
    ],
    [
      'path',
      {
        d: 'M20 7h2',
        key: '1o8tra',
      },
    ],
    [
      'path',
      {
        d: 'M7 20v2',
        key: '4gnj0m',
      },
    ],
    [
      'path',
      {
        d: 'M7 2v2',
        key: '1i4yhu',
      },
    ],
    [
      'rect',
      {
        x: '4',
        y: '4',
        width: '16',
        height: '16',
        rx: '2',
        key: '1vbyd7',
      },
    ],
    [
      'rect',
      {
        x: '8',
        y: '8',
        width: '8',
        height: '8',
        rx: '1',
        key: 'z9xiuo',
      },
    ],
  ],
  Upload: [
    [
      'path',
      {
        d: 'M12 3v12',
        key: '1x0j5s',
      },
    ],
    [
      'path',
      {
        d: 'm17 8-5-5-5 5',
        key: '7q97r8',
      },
    ],
    [
      'path',
      {
        d: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4',
        key: 'ih7n3h',
      },
    ],
  ],
  RadioTower: [
    [
      'path',
      {
        d: 'M4.9 16.1C1 12.2 1 5.8 4.9 1.9',
        key: 's0qx1y',
      },
    ],
    [
      'path',
      {
        d: 'M7.8 4.7a6.14 6.14 0 0 0-.8 7.5',
        key: '1idnkw',
      },
    ],
    [
      'circle',
      {
        cx: '12',
        cy: '9',
        r: '2',
        key: '1092wv',
      },
    ],
    [
      'path',
      {
        d: 'M16.2 4.8c2 2 2.26 5.11.8 7.47',
        key: 'ojru2q',
      },
    ],
    [
      'path',
      {
        d: 'M19.1 1.9a9.96 9.96 0 0 1 0 14.1',
        key: 'rhi7fg',
      },
    ],
    [
      'path',
      {
        d: 'M9.5 18h5',
        key: 'mfy3pd',
      },
    ],
    [
      'path',
      {
        d: 'm8 22 4-11 4 11',
        key: '25yftu',
      },
    ],
  ],
  Network: [
    [
      'rect',
      {
        x: '16',
        y: '16',
        width: '6',
        height: '6',
        rx: '1',
        key: '4q2zg0',
      },
    ],
    [
      'rect',
      {
        x: '2',
        y: '16',
        width: '6',
        height: '6',
        rx: '1',
        key: '8cvhb9',
      },
    ],
    [
      'rect',
      {
        x: '9',
        y: '2',
        width: '6',
        height: '6',
        rx: '1',
        key: '1egb70',
      },
    ],
    [
      'path',
      {
        d: 'M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3',
        key: '1jsf9p',
      },
    ],
    [
      'path',
      {
        d: 'M12 12V8',
        key: '2874zd',
      },
    ],
  ],
  Wifi: [
    [
      'path',
      {
        d: 'M12 20h.01',
        key: 'zekei9',
      },
    ],
    [
      'path',
      {
        d: 'M2 8.82a15 15 0 0 1 20 0',
        key: 'dnpr2z',
      },
    ],
    [
      'path',
      {
        d: 'M5 12.859a10 10 0 0 1 14 0',
        key: '1x1e6c',
      },
    ],
    [
      'path',
      {
        d: 'M8.5 16.429a5 5 0 0 1 7 0',
        key: '1bycff',
      },
    ],
  ],
  Cable: [
    [
      'path',
      {
        d: 'M17 19a1 1 0 0 1-1-1v-2a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2a1 1 0 0 1-1 1z',
        key: 'trhst0',
      },
    ],
    [
      'path',
      {
        d: 'M17 21v-2',
        key: 'ds4u3f',
      },
    ],
    [
      'path',
      {
        d: 'M19 14V6.5a1 1 0 0 0-7 0v11a1 1 0 0 1-7 0V10',
        key: '1mo9zo',
      },
    ],
    [
      'path',
      {
        d: 'M21 21v-2',
        key: 'eo0ou',
      },
    ],
    [
      'path',
      {
        d: 'M3 5V3',
        key: '1k5hjh',
      },
    ],
    [
      'path',
      {
        d: 'M4 10a2 2 0 0 1-2-2V6a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2a2 2 0 0 1-2 2z',
        key: '1dd30t',
      },
    ],
    [
      'path',
      {
        d: 'M7 5V3',
        key: '1t1388',
      },
    ],
  ],
  Server: [
    [
      'rect',
      {
        width: '20',
        height: '8',
        x: '2',
        y: '2',
        rx: '2',
        ry: '2',
        key: 'ngkwjq',
      },
    ],
    [
      'rect',
      {
        width: '20',
        height: '8',
        x: '2',
        y: '14',
        rx: '2',
        ry: '2',
        key: 'iecqi9',
      },
    ],
    [
      'line',
      {
        x1: '6',
        x2: '6.01',
        y1: '6',
        y2: '6',
        key: '16zg32',
      },
    ],
    [
      'line',
      {
        x1: '6',
        x2: '6.01',
        y1: '18',
        y2: '18',
        key: 'nzw8ys',
      },
    ],
  ],
  MessagesSquare: [
    [
      'path',
      {
        d: 'M16 10a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 14.286V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z',
        key: '1n2ejm',
      },
    ],
    [
      'path',
      {
        d: 'M20 9a2 2 0 0 1 2 2v10.286a.71.71 0 0 1-1.212.502l-2.202-2.202A2 2 0 0 0 17.172 19H10a2 2 0 0 1-2-2v-1',
        key: '1qfcsi',
      },
    ],
  ],
  Building2: [
    [
      'path',
      {
        d: 'M10 12h4',
        key: 'a56b0p',
      },
    ],
    [
      'path',
      {
        d: 'M10 8h4',
        key: '1sr2af',
      },
    ],
    [
      'path',
      {
        d: 'M14 21v-3a2 2 0 0 0-4 0v3',
        key: '1rgiei',
      },
    ],
    [
      'path',
      {
        d: 'M6 10H4a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-2',
        key: 'secmi2',
      },
    ],
    [
      'path',
      {
        d: 'M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16',
        key: '16ra0t',
      },
    ],
  ],
  Database: [
    [
      'ellipse',
      {
        cx: '12',
        cy: '5',
        rx: '9',
        ry: '3',
        key: 'msslwz',
      },
    ],
    [
      'path',
      {
        d: 'M3 5V19A9 3 0 0 0 21 19V5',
        key: '1wlel7',
      },
    ],
    [
      'path',
      {
        d: 'M3 12A9 3 0 0 0 21 12',
        key: 'mv7ke4',
      },
    ],
  ],
  LockKeyhole: [
    [
      'circle',
      {
        cx: '12',
        cy: '16',
        r: '1',
        key: '1au0dj',
      },
    ],
    [
      'rect',
      {
        x: '3',
        y: '10',
        width: '18',
        height: '12',
        rx: '2',
        key: '6s8ecr',
      },
    ],
    [
      'path',
      {
        d: 'M7 10V7a5 5 0 0 1 10 0v3',
        key: '1pqi11',
      },
    ],
  ],
  Mail: [
    [
      'path',
      {
        d: 'm22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7',
        key: '132q7q',
      },
    ],
    [
      'rect',
      {
        x: '2',
        y: '4',
        width: '20',
        height: '16',
        rx: '2',
        key: 'izxlao',
      },
    ],
  ],
  Bot: [
    [
      'path',
      {
        d: 'M12 8V4H8',
        key: 'hb8ula',
      },
    ],
    [
      'rect',
      {
        width: '16',
        height: '12',
        x: '4',
        y: '8',
        rx: '2',
        key: 'enze0r',
      },
    ],
    [
      'path',
      {
        d: 'M2 14h2',
        key: 'vft8re',
      },
    ],
    [
      'path',
      {
        d: 'M20 14h2',
        key: '4cs60a',
      },
    ],
    [
      'path',
      {
        d: 'M15 13v2',
        key: '1xurst',
      },
    ],
    [
      'path',
      {
        d: 'M9 13v2',
        key: 'rq6x2g',
      },
    ],
  ],
  RefreshCw: [
    [
      'path',
      {
        d: 'M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8',
        key: 'v9h5vc',
      },
    ],
    [
      'path',
      {
        d: 'M21 3v5h-5',
        key: '1q7to0',
      },
    ],
    [
      'path',
      {
        d: 'M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16',
        key: '3uifl3',
      },
    ],
    [
      'path',
      {
        d: 'M8 16H3v5',
        key: '1cv678',
      },
    ],
  ],
  Activity: [
    [
      'path',
      {
        d: 'M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2',
        key: '169zse',
      },
    ],
  ],
  Archive: [
    [
      'rect',
      {
        width: '20',
        height: '5',
        x: '2',
        y: '3',
        rx: '1',
        key: '1wp1u1',
      },
    ],
    [
      'path',
      {
        d: 'M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8',
        key: '1s80jp',
      },
    ],
    [
      'path',
      {
        d: 'M10 12h4',
        key: 'a56b0p',
      },
    ],
  ],
  BellRing: [
    [
      'path',
      {
        d: 'M10.268 21a2 2 0 0 0 3.464 0',
        key: 'vwvbt9',
      },
    ],
    [
      'path',
      {
        d: 'M22 8c0-2.3-.8-4.3-2-6',
        key: '5bb3ad',
      },
    ],
    [
      'path',
      {
        d: 'M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326',
        key: '11g9vi',
      },
    ],
    [
      'path',
      {
        d: 'M4 2C2.8 3.7 2 5.7 2 8',
        key: 'tap9e0',
      },
    ],
  ],
  Terminal: [
    [
      'path',
      {
        d: 'M12 19h8',
        key: 'baeox8',
      },
    ],
    [
      'path',
      {
        d: 'm4 17 6-6-6-6',
        key: '1yngyt',
      },
    ],
  ],
  Inbox: [
    [
      'polyline',
      {
        points: '22 12 16 12 14 15 10 15 8 12 2 12',
        key: 'o97t9d',
      },
    ],
    [
      'path',
      {
        d: 'M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z',
        key: 'oot6mr',
      },
    ],
  ],
  Wrench: [
    [
      'path',
      {
        d: 'M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.106-3.105c.32-.322.863-.22.983.218a6 6 0 0 1-8.259 7.057l-7.91 7.91a1 1 0 0 1-2.999-3l7.91-7.91a6 6 0 0 1 7.057-8.259c.438.12.54.662.219.984z',
        key: '1ngwbx',
      },
    ],
  ],
  FileText: [
    [
      'path',
      {
        d: 'M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z',
        key: '1oefj6',
      },
    ],
    [
      'path',
      {
        d: 'M14 2v5a1 1 0 0 0 1 1h5',
        key: 'wfsgrz',
      },
    ],
    [
      'path',
      {
        d: 'M10 9H8',
        key: 'b1mrlr',
      },
    ],
    [
      'path',
      {
        d: 'M16 13H8',
        key: 't4e002',
      },
    ],
    [
      'path',
      {
        d: 'M16 17H8',
        key: 'z1uh3a',
      },
    ],
  ],
  Clock: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '10',
        key: '1mglay',
      },
    ],
    [
      'path',
      {
        d: 'M12 6v6l4 2',
        key: 'mmk7yg',
      },
    ],
  ],
  Palette: [
    [
      'path',
      {
        d: 'M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z',
        key: 'e79jfc',
      },
    ],
    [
      'circle',
      {
        cx: '13.5',
        cy: '6.5',
        r: '.5',
        fill: 'currentColor',
        key: '1okk4w',
      },
    ],
    [
      'circle',
      {
        cx: '17.5',
        cy: '10.5',
        r: '.5',
        fill: 'currentColor',
        key: 'f64h9f',
      },
    ],
    [
      'circle',
      {
        cx: '6.5',
        cy: '12.5',
        r: '.5',
        fill: 'currentColor',
        key: 'qy21gx',
      },
    ],
    [
      'circle',
      {
        cx: '8.5',
        cy: '7.5',
        r: '.5',
        fill: 'currentColor',
        key: 'fotxhn',
      },
    ],
  ],
  UserRound: [
    [
      'circle',
      {
        cx: '12',
        cy: '8',
        r: '5',
        key: '1hypcn',
      },
    ],
    [
      'path',
      {
        d: 'M20 21a8 8 0 0 0-16 0',
        key: 'rfgkzh',
      },
    ],
  ],
  Users: [
    [
      'path',
      {
        d: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2',
        key: '1yyitq',
      },
    ],
    [
      'path',
      {
        d: 'M16 3.128a4 4 0 0 1 0 7.744',
        key: '16gr8j',
      },
    ],
    [
      'path',
      {
        d: 'M22 21v-2a4 4 0 0 0-3-3.87',
        key: 'kshegd',
      },
    ],
    [
      'circle',
      {
        cx: '9',
        cy: '7',
        r: '4',
        key: 'nufk8',
      },
    ],
  ],
  Info: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '10',
        key: '1mglay',
      },
    ],
    [
      'path',
      {
        d: 'M12 16v-4',
        key: '1dtifu',
      },
    ],
    [
      'path',
      {
        d: 'M12 8h.01',
        key: 'e9boi3',
      },
    ],
  ],
  Blocks: [
    [
      'path',
      {
        d: 'M10 22V7a1 1 0 0 0-1-1H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5a1 1 0 0 0-1-1H2',
        key: '1ah6g2',
      },
    ],
    [
      'rect',
      {
        x: '14',
        y: '2',
        width: '8',
        height: '8',
        rx: '1',
        key: '88lufb',
      },
    ],
  ],
  ArrowUpRight: [
    [
      'path',
      {
        d: 'M7 7h10v10',
        key: '1tivn9',
      },
    ],
    [
      'path',
      {
        d: 'M7 17 17 7',
        key: '1vkiza',
      },
    ],
  ],
  Search: [
    [
      'path',
      {
        d: 'm21 21-4.34-4.34',
        key: '14j7rj',
      },
    ],
    [
      'circle',
      {
        cx: '11',
        cy: '11',
        r: '8',
        key: '4ej97u',
      },
    ],
  ],
  CircleQuestionMark: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '10',
        key: '1mglay',
      },
    ],
    [
      'path',
      {
        d: 'M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3',
        key: '1u773s',
      },
    ],
    [
      'path',
      {
        d: 'M12 17h.01',
        key: 'p32p05',
      },
    ],
  ],
  CircleCheck: [
    [
      'circle',
      {
        cx: '12',
        cy: '12',
        r: '10',
        key: '1mglay',
      },
    ],
    [
      'path',
      {
        d: 'm16 9-5.5 5.5L8 12',
        key: 'xofnsj',
      },
    ],
  ],
  TriangleAlert: [
    [
      'path',
      {
        d: 'm21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3',
        key: 'wmoenq',
      },
    ],
    [
      'path',
      {
        d: 'M12 9v4',
        key: 'juzpu7',
      },
    ],
    [
      'path',
      {
        d: 'M12 17h.01',
        key: 'p32p05',
      },
    ],
  ],
  ChevronRight: [
    [
      'path',
      {
        d: 'm9 18 6-6-6-6',
        key: 'mthhwq',
      },
    ],
  ],
  ChevronDown: [
    [
      'path',
      {
        d: 'm6 9 6 6 6-6',
        key: 'qrunsl',
      },
    ],
  ],
  MailOpen: [
    [
      'path',
      {
        d: 'M21.2 8.4c.5.38.8.97.8 1.6v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V10a2 2 0 0 1 .8-1.6l8-6a2 2 0 0 1 2.4 0l8 6Z',
        key: '1jhwl8',
      },
    ],
    [
      'path',
      {
        d: 'm22 10-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 10',
        key: '1qfld7',
      },
    ],
  ],
  SearchX: [
    [
      'path',
      {
        d: 'm13.5 8.5-5 5',
        key: '1cs55j',
      },
    ],
    [
      'path',
      {
        d: 'm8.5 8.5 5 5',
        key: 'a8mexj',
      },
    ],
    [
      'circle',
      {
        cx: '11',
        cy: '11',
        r: '8',
        key: '4ej97u',
      },
    ],
    [
      'path',
      {
        d: 'm21 21-4.3-4.3',
        key: '1qie3q',
      },
    ],
  ],
  CheckCheck: [
    [
      'path',
      {
        d: 'M18 6 7 17l-5-5',
        key: '116fxf',
      },
    ],
    [
      'path',
      {
        d: 'm22 10-7.5 7.5L13 16',
        key: 'ke71qq',
      },
    ],
  ],
  Trash2: [
    [
      'path',
      {
        d: 'M10 11v6',
        key: 'nco0om',
      },
    ],
    [
      'path',
      {
        d: 'M14 11v6',
        key: 'outv1u',
      },
    ],
    [
      'path',
      {
        d: 'M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6',
        key: 'miytrc',
      },
    ],
    [
      'path',
      {
        d: 'M3 6h18',
        key: 'd0wm0j',
      },
    ],
    [
      'path',
      {
        d: 'M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2',
        key: 'e791ji',
      },
    ],
  ],
  Menu: [
    [
      'path',
      {
        d: 'M4 5h16',
        key: '1tepv9',
      },
    ],
    [
      'path',
      {
        d: 'M4 12h16',
        key: '1lakjw',
      },
    ],
    [
      'path',
      {
        d: 'M4 19h16',
        key: '1djgab',
      },
    ],
  ],
}
function Icon36({ name, size = 18, strokeWidth = 2, ...props }) {
  const nodes = glyphs36[name] || []
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {nodes.map(([Element, { key, ...attr }], index) => (
        <Element key={key ?? index} {...attr} />
      ))}
    </svg>
  )
}
function PickerRoot(props) {
  const field = React.useRef(null)
  return (
    <Anchor.Provider value={field}>
      <ComboboxPrimitive.Root {...props} />
    </Anchor.Provider>
  )
}
function AnchoredMap36({ item, Glyph, close, mapRef }) {
  const ref = React.useRef(null)
  const reduced = useReducedMotion()
  const Desc = CardDescription
  React.useLayoutEffect(() => {
    const el = ref.current
    const area = el.parentElement
    const map = mapRef.current
    let frame = 0
    let last = ''
    let didOpen = false
    let anim = null
    function place() {
      frame = 0
      const pin = area.querySelector('button.mark32[data-unitid="' + item.id + '"]')
      const glyph = pin?.querySelector('.identity')
      if (!glyph) {
        el.removeAttribute('data-ready')
        return
      }
      const b = area.getBoundingClientRect()
      const g = glyph.getBoundingClientRect()
      const btn = pin.getBoundingClientRect()
      const x = g.left - b.left - area.clientLeft - 5
      const y = g.top - b.top - area.clientTop - 5
      const w = area.clientWidth
      const h = area.clientHeight
      if (x <= -43 || x >= w || y <= -43 || y >= h) {
        el.removeAttribute('data-ready')
        return
      }
      const key = [x, y, w, h, btn.width, pin.className].join('/')
      if (last === key && el.hasAttribute('data-ready')) return
      last = key
      const edge = 7
      const below = h - 30 - y
      const above = y + 44 - edge
      const up = below < 218 && above > below
      const headEnd = up ? y + 44 : y + Math.min(218, below)
      const headStart = up ? y + 44 - Math.min(218, above) : y
      const zoom = area.querySelector('.zoom31')?.getBoundingClientRect()
      const avoid =
        zoom &&
        headStart < zoom.bottom - b.top + 8 &&
        headEnd > zoom.top - b.top - 8 &&
        x + 44 < zoom.left - b.left - 6
      const end = avoid ? zoom.left - b.left - 6 : w - edge
      const roomW = x + 44 - edge
      const roomE = end - x
      const west = pin.classList.contains('west33')
      const reverse = (west ? roomW : roomE) >= 226 ? west : roomW > roomE
      const space = reverse ? roomW : roomE
      const width = Math.min(278, space >= 226 ? space : end - edge)
      const left = Math.max(edge, Math.min(end - width, reverse ? x + 44 - width : x))
      Object.assign(el.style, {
        left: left + 'px',
        right: 'auto',
        width: width + 'px',
        top: up ? 'auto' : y + 'px',
        bottom: up ? h - y - 44 + 'px' : 'auto',
        maxHeight: Math.max(58, up ? above : below) + 'px',
      })
      el.dataset.up = String(up)
      el.dataset.flip = String(reverse)
      el.dataset.ready = 'true'
      if (!didOpen && !reduced) {
        const box = el.getBoundingClientRect()
        const inset = [btn.top - box.top, box.right - btn.right, box.bottom - btn.bottom, btn.left - box.left]
          .map((d) => Math.max(0, d) + 'px')
          .join(' ')
        anim = el.animate(
          [
            {
              clipPath: 'inset(' + inset + ' round 14px)',
            },
            {
              clipPath: 'inset(0px 0px 0px 0px round 14px)',
            },
          ],
          {
            duration: 225,
            easing: 'cubic-bezier(.22,1,.36,1)',
          },
        )
      }
      didOpen = true
    }
    function schedule() {
      if (!frame) frame = requestAnimationFrame(place)
    }
    const resize = new ResizeObserver(schedule)
    resize.observe(area)
    const pins = new MutationObserver(schedule)
    pins.observe(area, {
      childList: true,
      subtree: true,
    })
    map?.on('render', schedule)
    map?.on('moveend', schedule)
    place()
    return () => {
      map?.off('render', schedule)
      map?.off('moveend', schedule)
      pins.disconnect()
      resize.disconnect()
      cancelAnimationFrame(frame)
      anim?.cancel()
    }
  }, [item.id, mapRef, reduced])
  return (
    <motion.div
      className="detail32 anchored36"
      ref={ref}
      initial={false}
      exit={{
        opacity: 0,
      }}
      transition={{
        duration: reduced ? 0 : 0.12,
      }}
    >
      <Card className="info32" role="region" aria-label={nodeTitle(item)}>
        <CardHeader>
          <Glyph type={nodeTypeIndex(item)} />
          <div>
            <CardTitle>{nodeTitle(item)}</CardTitle>
            <Desc>{item.detail}</Desc>
          </div>
          <Button size="icon-sm" variant="ghost" aria-label={geoLabels.close} onClick={close}>
            <Icon36 name="X" size={14} />
          </Button>
        </CardHeader>
        <CardContent tabIndex={0} aria-label={nodeLocationLabels.latestMeasurements}>
          <h3>{nodeLocationLabels.latestMeasurements}</h3>
          {item.readings.length ? (
            <dl>
              {item.readings.map((r) => (
                <div key={r.id}>
                  <dt>{r.label}</dt>
                  <dd>{formatMapReading(r)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p>{nodeLocationLabels.noMeasurements}</p>
          )}
        </CardContent>
      </Card>
    </motion.div>
  )
}
function SettingsPlus({ onSection, focusSection, Glyph, standaloneServer = false }) {
  const es = settingsDirectory
  const [query, setQuery] = React.useState('')
  const small39 = useSmall37()
  const [category, setCategory] = React.useState('')
  const showServer = standaloneServer || focusSection === 'database'
  const [target, setTarget] = React.useState(focusSection || '')
  const search = React.useRef(null)
  const destination = React.useRef(null)
  const normalize = (value) =>
    value
      .trim()
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
  const term = normalize(query)
  const children = es.pages.filter((p) => p.id === 'mqtt' || p.id === 'database')
  const matches = (item) =>
    normalize(
      [es.groupTabs[item.group], item.title, item.description, ...(item.searchTerms || [])].join(' '),
    ).includes(term)
  const matchingChild = !!term && children.some(matches)
  const { canOpen, network, access } = useSettingsPage('home')
  const isPort = item => item.id === 'wifi' || item.id === 'ethernet'
  const detecting = !network.data && (network.loading || !!network.error)
  const available = es.pages.filter(item => !children.includes(item) && (
    canOpen(item.id) || (detecting && isPort(item) && access.canOpen(item.id))
  ))
  const groups = Object.entries(es.groupTabs).filter(([id]) => available.some((item) => item.group === id))
  if (category && (!small39 || !groups.some(([id]) => id === category))) setCategory('')
  const visible = available.filter(
    (item) =>
      (!small39 || !category || category === item.group) &&
      (matches(item) || (item.id === 'server' && matchingChild)),
  )
  const panels = Object.keys(es.groupTabs).filter((group) => visible.some((item) => item.group === group))
  const columns = [
    ['equipment', 'connections', 'integrations'],
    ['operation', 'viewer'],
  ]
    .map((names) => names.filter((name) => panels.includes(name)))
    .filter((names) => names.length)
  const [previousFocus, setPreviousFocus] = React.useState(focusSection)
  if (previousFocus !== focusSection) {
    setPreviousFocus(focusSection)
    if (focusSection) {
      setCategory('')
      setQuery('')
      setTarget(focusSection)
    }
  }
  React.useEffect(() => {
    if (!target) return
    const handle = requestAnimationFrame(() => {
      destination.current?.focus({
        preventScroll: true,
      })
      destination.current?.scrollIntoView({
        block: 'center',
        behavior: 'instant',
      })
    })
    return () => cancelAnimationFrame(handle)
  }, [target])
  const filter = (value) => {
    setTarget('')
    setQuery(value)
  }
  const clear = () => {
    filter('')
    search.current?.focus()
  }
  const row = (item) => {
    const server = item.id === 'server'
    const active =
      server ||
      [
        'nodes',
        'firmware',
        'radio',
        'mesh',
        'system',
        'wifi',
        'ethernet',
        'proxy',
        'server',
        'mqtt',
        'database',
        'certificates',
        'smtp',
        'ai',
        'bacnet',
        'external-mqtt',
        'external-mcp',
        'external-database',
        'updates',
        'system',
        'maintenance',
        'alarms',
        'quarantine',
        'backups',
        'logs',
        'diagnostic',
        'account',
        'users',
        'about',
        'timezone',
        'appearance',
      ].includes(item.id)
    const focused = target === item.id
    const content = (
      <React.Fragment>
        <span className="setting-icon36">
          {item.id === 'nodes' && Glyph ? (
            <Glyph type={2} />
          ) : (
            <Icon36 name={item.symbol} size={18} strokeWidth={1.75} />
          )}
        </span>
        <span className="setting-copy36">
          <strong>{item.title}</strong>
          <span>{item.description}</span>
        </span>
        {showServer && (
          <Badge variant="success" className="server-state37">
            {item.id === 'mqtt'
              ? settingsLabels.statuses.labels.connected
              : settingsLabels.statuses.labels.available}
          </Badge>
        )}
        {null}
      </React.Fragment>
    )
    return (
      <li key={item.id} data-destination={item.id}>
        {active ? (
          <Button
            type="button"
            className="setting-item36"
            variant="ghost"
            onClick={() => {
              setTarget('')
              onSection(item.id)
            }}
          >
            {content}
          </Button>
        ) : (
          <div
            className="setting-item36"
            tabIndex={focused ? -1 : undefined}
            ref={focused ? destination : undefined}
            data-target={focused || undefined}
          >
            {content}
          </div>
        )}
      </li>
    )
  }
  const section = (name) => {
    const items = visible.filter((p) => p.group === name)
    const ports = items.filter(isPort)
    const showDiscovery = name === 'connections' && ports.length > 0 && (detecting || network.error)
    const label = es.groupTabs[name]
    return (
      <Card className="setting-group36" key={name}>
        <CardHeader className="setting-heading36">
          <CardTitle>
            <h2>{label}</h2>
          </CardTitle>
        </CardHeader>
        <CardContent className="setting-body36">
          <ul className="setting-list36" aria-label={label}>
            {showDiscovery && (
              <li className="network-discovery">
                {network.loading ? <LoadingPanel label={settingsCopy.loadingSettings} /> : <>
                  <span role="alert">{network.error}</span>
                  <Action43 variant="outline" onClick={network.refresh}>{settingsCopy.actions.tryAgain}</Action43>
                </>}
              </li>
            )}
            {items.map(item => detecting && isPort(item) ? null : row(item))}
          </ul>
        </CardContent>
      </Card>
    )
  }
  if (showServer)
    return (
      <div className="settings36 server37">
        <Card className="setting-group36">
          <CardHeader className="setting-heading36">
            <CardTitle>
              <h2>{settingsLabels.serverSettings.services}</h2>
            </CardTitle>
          </CardHeader>
          <CardContent className="setting-body36">
            <ul className="setting-list36">{children.map(row)}</ul>
          </CardContent>
        </Card>
      </div>
    )
  return (
    <div className="settings36" data-searching={!!term} data-focused={!!target}>
      <div className="setting-bar36">
        {small39 && (
          <Categories37
            labels={[['all', es.home], ...groups]}
            label={es.configuration}
            current={category || 'all'}
            choose={(key) => {
              setTarget('')
              setCategory(key === 'all' ? '' : key)
            }}
          />
        )}
        <div className="setting-search36" role="search">
          <Icon36 name="Search" size={16} />
          <Input
            ref={search}
            type="text"
            autoComplete="off"
            placeholder={es.search}
            aria-label={es.search}
            value={query}
            onChange={(event) => filter(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape' && query) {
                event.stopPropagation()
                clear()
              }
            }}
          />
          {query && (
            <Button variant="ghost" type="button" aria-label={es.clearSearch} onClick={clear}>
              <Icon36 name="X" size={15} />
            </Button>
          )}
        </div>
      </div>
      {visible.length ? (
        <div className="setting-layout36" data-single={columns.length === 1}>
          {columns.map((column) => (
            <div key={column[0]} className="setting-column36">
              {column.map(section)}
            </div>
          ))}
        </div>
      ) : term ? (
        <Card className="setting-empty36">
          <strong role="status">{es.emptySearch}</strong>
          <Button type="button" variant="outline" onClick={clear}>
            {es.clearSearch}
          </Button>
        </Card>
      ) : null}
    </div>
  )
}
function BellCount47() {
  const { unread: total, loading } = useInbox()
  const last = React.useRef(loading ? null : total)
  const reduced = useReducedMotion()
  const previous = last.current ?? total
  React.useLayoutEffect(() => {
    if (!loading) last.current = total
  }, [total, loading])
  if (!total) return null
  const digits = (n) => (n > 99 ? '99+' : String(n))
  const value = digits(total)
  const old = digits(previous)
  const up = !reduced && total > previous
  return React.createElement(
    WorkspaceBadge,
    {
      className: 'bellCount47',
      'aria-hidden': true,
      'data-count47': total,
      'data-appear47': up && !previous,
    },
    ...Array.from(value).map((digit, i) => {
      const place = value.length - i - 1
      const change = up && previous > 0 && digit !== old[old.length - 1 - place]
      return (
        <span key={place} className="place47">
          <motion.span
            key={digit}
            initial={
              change
                ? {
                    y: '88%',
                    opacity: 0,
                  }
                : false
            }
            animate={{
              y: 0,
              opacity: 1,
            }}
            transition={{
              duration: 0.24,
              ease: [0.22, 0.72, 0.24, 1],
            }}
          >
            {digit}
          </motion.span>
        </span>
      )
    }),
  )
}
function ArrivalBell48() {
  const { unread: total, loading } = useInbox()
  const previous = React.useRef(loading ? null : total)
  const node = React.useRef(null)
  const reduce = useReducedMotion()
  React.useLayoutEffect(() => {
    if (loading) return
    const rising = previous.current !== null && total > previous.current
    previous.current = total
    const root = node.current
    if (
      !root ||
      !rising ||
      reduce ||
      matchMedia('(prefers-reduced-motion: reduce)').matches ||
      !root.getClientRects().length
    )
      return
    const bell = root.firstElementChild
    const clapper = bell.querySelector('.bellClapper') || bell.querySelector('path')
    const motions = []
    function move(el, frames, duration, delay = 0) {
      if (el && el.animate)
        motions.push(
          el.animate(frames, {
            duration,
            delay,
            easing: 'linear',
          }),
        )
    }
    const swing = [0, 17, -13, 9, -5, 2, 0]
    move(
      bell,
      swing.map((a) => ({
        transform: 'rotate(' + a + 'deg)',
        transformOrigin: '50% 11%',
        easing: 'cubic-bezier(.36,.03,.35,1)',
      })),
      800,
    )
    move(
      clapper,
      [0, -2.4, 1.9, -1.3, 0.7, 0].map((x, i) => ({
        transform: 'translateX(' + x + 'px)',
        stroke: i > 0 && i < 5 ? '#fbbd01' : 'currentColor',
        strokeWidth: i > 0 && i < 5 ? '2.65' : '1.8',
        easing: 'ease-in-out',
      })),
      745,
      48,
    )
    for (const path of root.querySelectorAll('.echo48 path')) {
      const dir = path === path.parentNode.firstElementChild ? -1 : 1
      move(
        path,
        [
          {
            opacity: 0,
            strokeDashoffset: 1,
            transform: 'translateX(0)',
          },
          {
            offset: 0.36,
            opacity: 0.83,
            strokeDashoffset: 0,
            transform: 'translateX(' + dir + 'px)',
          },
          {
            opacity: 0,
            strokeDashoffset: 0,
            transform: 'translateX(' + dir * 2.7 + 'px)',
          },
        ],
        590,
        45,
      )
    }
    if (total > 1)
      move(
        root.querySelector('.bellCount47'),
        [
          {
            scale: 1,
          },
          {
            scale: 1.16,
            offset: 0.4,
          },
          {
            scale: 1,
          },
        ],
        320,
      )
    return () => motions.forEach((a) => a.cancel())
  }, [total, reduce, loading])
  return (
    <span className="arrival48" ref={node} aria-hidden>
      <ServiceIcon n={5} />
      <svg
        className="echo48"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.6}
        strokeLinecap="round"
      >
        <path pathLength={1} d="M3.3 4.3Q.8 7 .9 10.4" />
        <path pathLength={1} d="M21.6 6.5Q23.6 9 23.2 12.4" />
      </svg>
      <BellCount47 />
    </span>
  )
}
function NotificationsPlus({ dark, onSettings }) {
  const t = settingsCopy.notification
  const Tabs = WorkspaceTabs
  const TabsList = WorkspaceTabsList
  const TabsTrigger = WorkspaceTabsTrigger
  const TabsContent = WorkspaceTabsContent
  const ReviewSearch = PickerField
  const ItemGroup = WorkspaceItemGroup
  const AlertDialog = WorkspaceAlertDialog
  const AlertDialogTrigger = WorkspaceAlertDialogTrigger
  const AlertDialogContent = WorkspaceAlertDialogContent
  const AlertDialogHeader = WorkspaceAlertDialogHeader
  const AlertDialogTitle = WorkspaceAlertDialogTitle
  const AlertDialogDescription = WorkspaceAlertDialogDescription
  const AlertDialogFooter = WorkspaceAlertDialogFooter
  const AlertDialogCancel = WorkspaceAlertDialogCancel
  const AlertDialogAction = WorkspaceAlertDialogAction
  const Collapsible = WorkspaceCollapsible
  const CollapsibleTrigger = WorkspaceCollapsibleTrigger
  const CollapsibleContent = WorkspaceCollapsibleContent
  const root = React.useRef(null)
  const [wide, setWide] = React.useState(false)
  const [selected, select] = React.useState('')
  const [query, setQuery] = React.useState('')
  const [filter, setFilter] = React.useState('all')
  const [confirm, setConfirm] = React.useState(false)
  const { items: data, remote, scenario, sessionOnly, loading } = useInbox()
  const { confirm: canConfirm } = useOperationAccess()
  const { unread, read, hasOlder } = remote
  const unavailable = !canConfirm || scenario === 'offline' || remote.busy
  const canClear = !unavailable && read > 0 && scenario !== 'storage'
  const readLabel = (item) =>
    sessionOnly.includes(item.id) ? t.sessionOnly : item.read ? t.acked : t.pending
  React.useLayoutEffect(() => {
    const update = () => setWide(root.current.clientWidth >= 790)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(root.current)
    return () => observer.disconnect()
  }, [])
  const search = query.trim().toLocaleLowerCase(viewerLocale)
  const visible = data
    .filter(
      (item) =>
        (filter === 'all' || !item.read) &&
        [item.title, item.detail, item.target].join(' ').toLocaleLowerCase(viewerLocale).includes(search),
    )
    .sort(
      (a, b) =>
        Number((b.generated47 && !b.read) || 0) - Number((a.generated47 && !a.read) || 0) ||
        Number(b.active) - Number(a.active) ||
        (a.active && b.active ? Number(b.severity === 'critical') - Number(a.severity === 'critical') : 0),
    )
  const current = visible.find((i) => i.id === selected) ?? (wide ? visible[0] : null)
  const tab = () => root.current?.querySelector('[role="tab"][aria-selected="true"]') ?? false
  const focusTab = () => requestAnimationFrame(() => tab()?.focus?.())
  const report = (title, type = 'success') =>
    root.current && toast.add({
      type,
      title,
    })
  const review = async (id) => {
    if (unavailable) return
    try {
      const result = await remote.review(id ? [id] : undefined)
      if (result === 'session') report(id ? t.sessionReviewed : t.sessionAllReviewed, 'warning')
      else report(id ? t.reviewedResult : t.allReviewed)
      if (filter === 'pending' || !id) focusTab()
      else
        requestAnimationFrame(() =>
          root.current?.querySelector('[data-chosen="true"]')?.focus({
            preventScroll: true,
          }),
        )
    } catch {
      report(t.ackError, 'error')
    }
  }
  const removeRead = async () => {
    if (!canClear) return
    try {
      if (await remote.clearRead()) report(t.cleared)
      else report(t.clearError, 'error')
    } catch {
      report(t.clearError, 'error')
    } finally {
      setConfirm(false)
    }
  }
  const loadMore = async () => {
    try {
      await remote.older()
    } catch {
      report(t.olderError, 'error')
    }
  }
  const status = (i) => {
    const uncertain = i.active && (!i.observable || scenario === 'offline')
    const aiWarning = i.destination === 'ai' && i.severity === 'warning'
    const state = uncertain
      ? t.uncertain
      : i.active
        ? t.active
        : aiWarning
          ? t.warning
          : i.severity === 'recovery'
            ? t.recovered
            : t.information
    const tone = uncertain
      ? 'secondary'
      : i.active || aiWarning
        ? i.severity === 'critical'
          ? 'destructive'
          : 'warning'
        : i.severity === 'recovery'
          ? 'success'
          : 'secondary'
    const icon = uncertain
      ? 'CircleQuestionMark'
      : i.severity === 'recovery'
        ? 'CircleCheck'
        : i.severity === 'info'
          ? 'Info'
          : 'TriangleAlert'
    return {
      tone,
      state,
      icon,
    }
  }
  const stamp = (i) => t.timeLabel.replace('{date}', i.at).replace('{age}', i.age)
  const summary = (i) => {
    const { state, tone, icon } = status(i)
    return (
      <React.Fragment>
        <span className="ntIcon36" data-tone={tone}>
          <Icon36 name={icon} size={19} strokeWidth={1.85} />
        </span>
        <span className="ntText36">
          <span className="ntMeta36">
            <span>{i.target}</span>
            <time title={i.at} aria-label={stamp(i)}>
              {i.age}
            </time>
          </span>
          <span className="ntHeading36">
            <span>{i.title}</span>
            <span className="reserve37" aria-hidden="true">
              {i.title}
            </span>
          </span>
          <span className="ntLine36">
            <Badge wrap variant={tone}>
              {state}
            </Badge>
            <span className="ntRead36">{readLabel(i)}</span>
          </span>
        </span>
        <Icon36 name={wide ? 'ChevronRight' : 'ChevronDown'} className="ntChevron36" size={16} />
      </React.Fragment>
    )
  }
  const details = (i) => {
    const { tone, state, icon } = status(i)
    return (
      <section className="ntDetail36" key={i.id} aria-label={t.details}>
        {wide && (
          <React.Fragment>
            <div className="ntHeader36">
              <span className="ntIcon36" data-tone={tone}>
                <Icon36 name={icon} size={21} />
              </span>
              <div>
                <strong>{i.target}</strong>
                <time aria-label={stamp(i)}>{i.at}</time>
              </div>
              <Badge variant={tone} wrap>
                {state}
              </Badge>
            </div>
            <h2>{i.title}</h2>
          </React.Fragment>
        )}
        <p>{i.detail}</p>
        {i.evolution.length > 1 && (
          <ol aria-label={t.evolution}>
            {i.evolution.map(({ at, message }, index) => {
              const time = new Date(at * 1000).toLocaleString(viewerLocale)
              return (
                <li key={index}>
                  <time>{time}</time>
                  <span>{message}</span>
                </li>
              )
            })}
          </ol>
        )}
        <div className="ntDetailActions36">
          <Button
            type="button"
            className="ntLink36"
            size="sm"
            variant="outline"
            onClick={() => onSettings(i.destination)}
          >
            {i.link}
            <Icon36 name="ArrowUpRight" size={16} />
          </Button>
          {canConfirm && !i.read ? (
            <Button
              busy={remote.reviewing(i.id)} disabled={unavailable}
              type="button"
              className="ntAck36"
              size="sm"
              onClick={() => review(i.id)}
            >
              <Icon36 name="MailOpen" size={15} />
              {t.ack}
            </Button>
          ) : (
            i.read && (
              <span className="ntRead36">
                <Icon36 name="MailOpen" size={15} />
                {readLabel(i)}
              </span>
            )
          )}
        </div>
      </section>
    )
  }
  const showEmpty = () => (
    <div className="ntEmpty36" role="status">
      <Icon36 name={search ? 'SearchX' : 'Inbox'} size={29} />
      <strong>{search ? t.emptySearch : filter === 'pending' ? t.emptyPending : t.empty}</strong>
      <p>{search || filter !== 'all' ? t.filteredHelp : t.emptyHelp}</p>
      {(search || filter !== 'all') && (
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setFilter('all')
            setQuery('')
            focusTab()
          }}
        >
          {t.resetFilters}
        </Button>
      )}
    </div>
  )
  return (
    <div
      ref={root}
      className="notifications36"
      data-wide={wide}
      data-theme={dark ? 'dark' : 'light'}
      aria-busy={loading}
    >
      <NotificationStatus />
      <Card className="ntCard36">
        <Tabs value={filter} onValueChange={(value) => setFilter(String(value))} className="ntTabs36">
          <div className="ntTool36" data-notification-controls="">
            <TabsList aria-label={t.filterLabel} variant="line" className="ntFilter36">
              <TabsTrigger value="all">
                {t.all}
                <span>{read + unread}</span>
              </TabsTrigger>
              <TabsTrigger value="pending">
                {t.pending}
                <span>{unread}</span>
              </TabsTrigger>
            </TabsList>
            <div className="ntSearch36">
              <ReviewSearch
                id="notification-search"
                label={t.searchLabel}
                value={query}
                onValueChange={setQuery}
              />
            </div>
            {canConfirm && (
              <div className="ntBulk36">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  busy={remote.reviewing()} disabled={!unread || unavailable}
                  onClick={() => review()}
                >
                  <Icon36 name="CheckCheck" size={16} />
                  {t.ackAll}
                </Button>
                <AlertDialog open={confirm} onOpenChange={setConfirm}>
                  <AlertDialogTrigger
                    disabled={!canClear}
                    render={<Button type="button" variant="outline" size="sm" />}
                  >
                    <Icon36 name="Trash2" size={15} />
                    {t.clearRead}
                  </AlertDialogTrigger>
                  <AlertDialogContent
                    forceBackdrop
                    className="max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto"
                    finalFocus={tab}
                  >
                    <AlertDialogHeader>
                      <AlertDialogTitle>{t.clearTitle}</AlertDialogTitle>
                      <AlertDialogDescription>{t.clearDetail}</AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel>{settingsCopy.actions.cancel}</AlertDialogCancel>
                      <AlertDialogAction variant="destructive" busy={remote.action === 'clear'} disabled={!canClear} onClick={removeRead}>
                        {t.clearConfirm}
                      </AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              </div>
            )}
          </div>
          {['all', 'pending'].map((value) => (
            <TabsContent value={value} key={value} className="ntContent36" data-notification-events="">
              {value === filter && (
                <div className="ntBody36" data-detail={wide && !!current}>
                  <div className="ntList36">
                    {visible.length ? (
                      <ItemGroup className="ntGroup36">
                        {visible.map((i) => {
                          const chosen = i.id === current?.id
                          const row = (
                            <Button
                              type="button"
                              className="ntRow36"
                              variant="ghost"
                              data-read={i.read}
                              data-chosen={chosen}
                            />
                          )
                          return wide ? (
                            <div key={i.id} role="listitem">
                              {React.cloneElement(
                                row,
                                {
                                  onClick: () => select(i.id),
                                  'aria-pressed': chosen,
                                },
                                summary(i),
                              )}
                            </div>
                          ) : (
                            <Collapsible
                              role="listitem"
                              key={i.id}
                              open={chosen}
                              onOpenChange={(open) => select(open ? i.id : '')}
                            >
                              <CollapsibleTrigger render={row}>{summary(i)}</CollapsibleTrigger>
                              <CollapsibleContent>{details(i)}</CollapsibleContent>
                            </Collapsible>
                          )
                        })}
                      </ItemGroup>
                    ) : (
                      showEmpty()
                    )}
                    {hasOlder && (
                      <div className="ntMore36">
                        <Button
                          variant="ghost"
                          size="sm"
                          busy={remote.action === 'older'} disabled={remote.busy || scenario === 'offline'}
                          onClick={loadMore}
                        >
                          {t.older}
                          <Icon36 name="ChevronDown" size={15} />
                        </Button>
                      </div>
                    )}
                  </div>
                  {wide && current && <div className="ntPreview36">{details(current)}</div>}
                </div>
              )}
            </TabsContent>
          ))}
        </Tabs>
      </Card>
      {data.length > 0 && (
        <p className="ntHint36">
          <Icon36 name="Info" size={14} />
          {t.help}
        </p>
      )}
    </div>
  )
}
const exchangeText36 = {
  heading: interfaceCopy.history,
  ...interfaceCopy.exchangeLog,
}
const exchangeClock36 = new Intl.DateTimeFormat(viewerLocale, {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})
const ExchangeItem36 = React.memo(function ExchangeItem36({ event }) {
  const Group = WorkspaceCollapsible
  const Trigger = WorkspaceCollapsibleTrigger
  const Content = WorkspaceCollapsibleContent
  const Frame = RawFrame
  const tx = event.request_hex
  const rx = event.response_hex
  const fn = (tx.split(' ')[1] || '').toUpperCase()
  const instant = new Date(event.created * 1000)
  const title = modbusConsoleText.functions[parseInt(fn, 16)] || '0x' + fn
  const label = modbusConsoleText.exchange
    .replace('{name}', event.node_name || modbusConsoleText.nodeFallback)
    .replace('{id}', String(event.node_id))
    .replace('{slave}', String(event.slave_id))
  const tone =
    event.state === 'completed'
      ? 'valid'
      : event.state === 'modbus_error'
        ? 'exception'
        : rawActive(event.state)
          ? 'pending'
          : 'uncertain'
  return (
    <Group className="exchangeEntry36" data-status={tone}>
      <Trigger render={<Button type="button" variant="ghost" />} className="exchangeRow36">
        <time dateTime={instant.toISOString()} title={notificationTime.format(instant)}>
          {exchangeClock36.format(instant)}
        </time>
        <span className="exchangeNode36">
          {event.node_name || modbusConsoleText.nodeFallback}
          <span className="sr-only">
            {' \u00B7 '}
            {modbusConsoleText.node} {event.node_id}
          </span>
        </span>
        <span className="exchangeFn36">{title}</span>
        <Badge
          variant={
            tone === 'valid'
              ? 'success'
              : tone === 'exception'
                ? 'destructive'
                : tone === 'pending'
                  ? 'secondary'
                  : 'warning'
          }
        >
          {exchangeText36[tone]}
        </Badge>
        <Icon36 name="ChevronDown" size={15} aria-hidden="true" />
      </Trigger>
      <Content className="exchangeContent36">
        <div className="frames34 exchangeFrames36">
          <p>{label}</p>
          <Frame
            title={modbusConsoleText.request}
            text={tx}
            placeholder={modbusConsoleText.noRequest}
            copyable={false}
            showLength
          />
          <Frame
            title={modbusConsoleText.response}
            text={rx || ''}
            placeholder={tone === 'uncertain' ? exchangeText36.missing : modbusConsoleText.noResponse}
            copyable={false}
            showLength
          />
        </div>
      </Content>
    </Group>
  )
})
function Exchange36({ history, storageFailed }) {
  if (!history.length) return null
  return (
    <Card className="exchangeLog36" aria-label={exchangeText36.heading}>
      <CardHeader>
        <CardTitle>
          <h2>{exchangeText36.heading}</h2>
        </CardTitle>
        <span className="exchangeScope36">
          {storageFailed ? exchangeText36.storage : exchangeText36.scope}
        </span>
      </CardHeader>
      <CardContent>
        <div aria-hidden="true" className="exchangeHeader36">
          <span>{exchangeText36.hour}</span>
          <span>{modbusConsoleText.node}</span>
          <span>{modbusConsoleText.function}</span>
          <span>{exchangeText36.result}</span>
        </div>
        {history.map((event) => (
          <ExchangeItem36 key={event.id} event={event} />
        ))}
      </CardContent>
    </Card>
  )
}
function Categories37({ labels, label, current, choose }) {
  const Tabs = WorkspaceTabs
  const List = PositionedTabList
  const Tab = WorkspaceTabsTrigger
  const field = React.useRef(null)
  const reduced = useReducedMotion()
  React.useLayoutEffect(() => {
    const el = field.current?.querySelector('[role=tab][aria-selected=true]')
    if (!el) return
    const box = el.parentElement.parentElement
    const r = el.getBoundingClientRect()
    const a = box.getBoundingClientRect()
    const dx = Math.max(0, r.right - a.right + 6) + Math.min(0, r.left - a.left - 6)
    if (dx)
      box.scrollBy({
        left: dx,
        behavior: reduced ? 'instant' : 'smooth',
      })
  }, [current, reduced])
  return (
    <div className="filter37" ref={field}>
      <Tabs value={current} onValueChange={choose}>
        <List className="categories37" aria-label={label}>
          {labels.map(([key, name]) => (
            <Tab value={key} key={key}>
              {name}
            </Tab>
          ))}
        </List>
      </Tabs>
    </div>
  )
}
function SettingsPath37({ section, choose }) {
  const Back = ChevronLeftIcon
  const Chevron = ChevronRightIcon
  const title = [
    'nodes',
    'firmware',
    'radio',
    'wifi',
    'ethernet',
    'proxy',
    'server',
    'mqtt',
    'database',
    'certificates',
    'smtp',
    'ai',
    'bacnet',
    'external-mqtt',
    'external-mcp',
    'external-database',
    'updates',
    'system',
    'maintenance',
    'alarms',
    'quarantine',
    'backups',
    'logs',
    'diagnostic',
    'account',
    'users',
    'about',
    'timezone',
    'appearance',
  ].includes(section)
    ? names44[section] || settingsLabels.pages.find((p) => p.id === section).title
    : section === 'system'
      ? settingsRoutes.system
      : section === 'mesh'
        ? settingsRoutes.route[0]
        : section === 'mqtt'
          ? settingsRoutes.route[1]
          : settingsLabels.pages.find((p) => p.id === 'server').title
  const parent = ['mqtt', 'database'].includes(section) ? 'server' : null
  const label = parent ? settingsLabels.pages.find((p) => p.id === 'server').title : navigationItems[6]
  return (
    <div className="path6 route37" data-section36={section}>
      {parent && (
        <React.Fragment>
          <Button variant="ghost" className="goBack6 first37" onClick={() => choose(6)}>
            {navigationItems[6]}
          </Button>
          <Chevron size={17} className="first37" />
        </React.Fragment>
      )}
      <Button variant="ghost" className="goBack6" onClick={() => choose(6, parent)}>
        <Back />
        {label}
      </Button>
      <Chevron size={17} />
      <h1 tabIndex={-1}>{title}</h1>
    </div>
  )
}
const Sheet37 = Sheet
const SheetPanel37 = SheetContent
const SheetHead37 = SheetHeader
const SheetTitle37 = SheetTitle
const NavGlyph37 = ServiceIcon
function useSmall37() {
  const [small, setSmall] = React.useState(() => matchMedia('(max-width:760px)').matches)
  React.useEffect(() => {
    const q = matchMedia('(max-width:760px)')
    const listener = () => setSmall(q.matches)
    q.addEventListener('change', listener)
    return () => q.removeEventListener('change', listener)
  }, [])
  return small
}
function MobileMenu37({ choose, page }) {
  const [open, setOpen] = React.useState(false)
  const small = useSmall37()
  const { dark } = React.useContext(WorkspaceContext)
  const unread47 = useInbox().unread
  const Trigger = SheetTrigger
  if (!small && open) setOpen(false)
  if (!small) return null
  const item = (n) => (
    <Button
      variant="ghost"
      key={n}
      aria-current={n === page ? 'page' : undefined}
      aria-label={n === 5 && unread47 ? navigationItems[n] + ' (' + unread47 + ')' : navigationItems[n]}
      onClick={() => {
        setOpen(false)
        choose(n)
      }}
    >
      {n === 5 ? <ArrivalBell48 /> : <NavGlyph37 n={n} />}
      <span>{navigationItems[n]}</span>
    </Button>
  )
  return (
    <Sheet37 open={open} onOpenChange={setOpen}>
      <Trigger
        render={
          <Button size="icon" variant="ghost" className="mobile-menu37" aria-label={workspaceLabels.more} />
        }
      >
        <Icon36 name="Menu" size={22} />
      </Trigger>
      <SheetPanel37 side="left" className="menuSheet37" aria-describedby={undefined}>
        <SheetHead37>
          <SheetTitle37 aria-label={workspaceLabels.more}>
            <img
              className="mobile-signature38"
              alt={workspaceLabels.app}
              src={iconData(artwork.logos[dark ? 0 : 2], 158, 27.497)}
              width="158"
              height="27.497"
            />
          </SheetTitle37>
        </SheetHead37>
        <nav aria-label={workspaceLabels.routes}>
          <div className="nav-grid37">{[0, 1, 2, 3].map(item)}</div>
          <div className="nav-rows37">{[4, 5, 6].map(item)}</div>
          <div className="nav-rows37 nav-end37">{[7, 8].map(item)}</div>
        </nav>
      </SheetPanel37>
    </Sheet37>
  )
}
function Inbox37({ visible, setVisible, choose, fleet, dark }) {
  const small = useSmall37()
  const { scenario, items, loading } = useInbox()
  const nodes = React.useMemo(() => fleet.map((node) => locationItem(node, dark)), [fleet, dark])
  const leave = React.useRef(false)
  const heading = React.useRef(null)
  React.useEffect(() => {
    if (visible) leave.current = false
  }, [visible])
  const restore = () =>
    leave.current ? false : document.querySelector(small ? '.mobile-menu37' : '.rail .slot5')
  return (
    <Sheet37 open={visible} onOpenChange={setVisible}>
      <SheetPanel37
        className="inboxSheet37"
        side={small ? 'bottom' : 'right'}
        aria-describedby={undefined}
        initialFocus={() => heading.current}
        finalFocus={restore}
      >
        <SheetHead37>
          <SheetTitle37 ref={heading} tabIndex={-1}>
            {navigationItems[5]}
          </SheetTitle37>
        </SheetHead37>
        {loading ? (
          <LoadingPanel />
        ) : scenario === 'denied' || (!items.length && scenario !== 'empty') ? (
          <div className="notifications36" data-theme={dark ? 'dark' : 'light'}>
            <NotificationStatus />
          </div>
        ) : (
          <NotificationsPlus
            nodes={nodes}
            dark={dark}
            onSettings={(id) => {
              leave.current = true
              setVisible(false)
              choose(6, id)
            }}
          />
        )}
      </SheetPanel37>
    </Sheet37>
  )
}
export {
  AnchoredMap36,
  ArrivalBell48,
  BellCount47,
  Exchange36,
  Inbox37,
  MobileMenu37,
  PickerRoot,
  SettingsPath37,
  SettingsPlus,
}
